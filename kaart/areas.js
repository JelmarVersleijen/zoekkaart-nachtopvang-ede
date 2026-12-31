// Everything within a distance of a shape, such as the ground within 100 m of a school. The outline of such an area is
// never computed: a line of twice the distance around the shape covers it, and the browser draws that at once.
"use strict";

/** Outlines of homes, play places and so on, in groups of neighbours, so that only the ones in view are drawn. */
class Outlines {
  static GROUP = 64; // outlines

  /**
   * `points` is the number of points of every outline, negative for a hole in the outline before it. `x` and `y` are the
   * coordinates of those points in metres. `reach` is the greatest distance for which an outline makes a difference, from
   * high to low. Without it they always do.
   */
  constructor(points, x, y, reach) {
    Object.assign(this, { points, x, y });
    this.groups = [];
    for (let outline = 0, p = 0; outline < points.length;) {
      const group = { outline, start: p, box: [Infinity, Infinity, -Infinity, -Infinity] };
      group.reach = reach?.[outline] ?? Infinity;
      const end = outline + Outlines.GROUP;
      for (; outline < points.length && (outline < end || points[outline] < 0); outline++) {
        for (const next = p + Math.abs(points[outline]); p < next; p++) {
          group.box[0] = Math.min(group.box[0], x[p]);
          group.box[1] = Math.min(group.box[1], y[p]);
          group.box[2] = Math.max(group.box[2], x[p]);
          group.box[3] = Math.max(group.box[3], y[p]);
        }
      }
      group.last = outline;
      this.groups.push(group);
    }
  }

  /** From the arrays of data.js, in which every point is relative to the one before it, in steps of `step` metres. */
  static fromSteps({ points, dx, dy, reach }, step) {
    const [x, y] = [dx, dy].map((relative) => {
      let sum = 0;
      return Float32Array.from(relative, (d) => (sum += d) * step);
    });
    return new Outlines(points, x, y, reach);
  }

  static fromPoints(points) {
    const [x, y] = [0, 1].map((axis) => Float32Array.from(points, (point) => point[axis]));
    return new Outlines(new Uint8Array(points.length).fill(1), x, y);
  }

  /** The outlines of a group as one path. A single point becomes a very short line, which gets round ends. */
  path(group) {
    if (group.path) return group.path;
    group.path = new Path2D();
    for (let { outline, start: p } = group; outline < group.last; outline++) {
      const end = p + Math.abs(this.points[outline]);
      group.path.moveTo(this.x[p], this.y[p]);
      if (this.points[outline] === 1) group.path.lineTo(this.x[p] + 0.05, this.y[p++]);
      else {
        for (p++; p < end; p++) group.path.lineTo(this.x[p], this.y[p]);
        group.path.closePath();
      }
    }
    return group.path;
  }

  /** Covers the outlines and everything within `distance` metres of them, as far as it touches the view. With an `edge`
   *  it does so for that many metres more. */
  draw(pen, view, distance, edge = 0) {
    const wide = distance + edge;
    pen.lineWidth = 2 * wide;
    for (const group of this.groups) {
      if (group.reach < distance) return; // the groups after this one reach less far
      const [x0, y0, x1, y1] = group.box;
      if (x0 - wide > view[2] || y0 - wide > view[3] || x1 + wide < view[0] || y1 + wide < view[1]) continue;
      pen.stroke(this.path(group));
      pen.fill(this.path(group), "evenodd");
    }
  }
}

/**
 * The line around all cells of a grid with a value of at most `limit`, as closed lines of points [column, row]. Between the
 * middles of two cells it runs where the value passes the limit, so it does not follow the squares. `values` goes row by
 * row, and is infinite on the edge of the grid.
 */
function contour(values, columns, limit) {
  const isIn = (k) => values[k] <= limit;
  // The line passes between cell k and the next one in its row at place 2k, and between k and the one below at 2k + 1.
  const following = new Map();
  for (let k = 0; k + columns + 1 < values.length; k++) {
    const count = isIn(k) + isIn(k + 1) + isIn(k + columns) + isIn(k + columns + 1);
    if (count === 0 || count === 4) continue;
    // Around the middle between four cells, clockwise: from where that comes in to where it goes out again
    const around = [k, k + 1, k + columns + 1, k + columns].map(isIn);
    const places = [2 * k, 2 * k + 3, 2 * (k + columns), 2 * k + 1];
    for (let i = 0; i < 4; i++) {
      if (around[i] || !around[(i + 1) % 4]) continue;
      let out = i + 1;
      while (around[(out + 1) % 4]) out++;
      following.set(places[i], places[out % 4]);
    }
  }
  const point = (place) => {
    const [k, down] = [place >> 1, place & 1];
    const [a, b] = [values[k], values[down ? k + columns : k + 1]];
    const part = Number.isFinite(a) && Number.isFinite(b) ? (limit - a) / (b - a) : 0.5;
    const [column, row] = [k % columns, Math.floor(k / columns)];
    return down ? [column, row + part] : [column + part, row];
  };
  const lines = [];
  for (const first of following.keys()) {
    const line = [];
    for (let place = first; following.has(place);) {
      line.push(point(place));
      const next = following.get(place);
      following.delete(place);
      place = next;
    }
    lines.push(line);
  }
  return lines;
}

/**
 * A canvas on the map for shapes in metres from the point `origin` [x, y], with north up. It is painted again after every
 * movement of the map. `paint` gets three things:
 * - `area(opacity, draw)`, for shapes that count as one area. Whatever `draw` does with the pen it gets, places where
 *   shapes overlap are not darker than the rest.
 * - `view`, the box [xmin, ymin, xmax, ymax] that is in sight
 * - `pixel`, the size of a pixel in metres
 */
const MetreCanvas = L.Canvas.extend({
  initialize(origin, paint, options) {
    L.Canvas.prototype.initialize.call(this, options);
    Object.assign(this, { origin, paint });
  },

  /** Leaflet calls this after every movement, on an empty canvas. */
  _draw() {
    const { width, height } = this._container;
    if (!width || !height) return;
    const scale = this._map.options.crs.scale(this._map.getZoom()); // pixels of the page per metre
    const corner = this._bounds.min;
    const size = this._bounds.getSize();
    const origin = this._map.latLngToLayerPoint([this.origin[1], this.origin[0]]).subtract(corner);
    const sharp = width / size.x; // pixels of the screen per pixel of the page
    const view = [-origin.x, origin.y - size.y, size.x - origin.x, origin.y].map((pixels) => pixels / scale);

    // Every area is first drawn on a second canvas that all layers share, and from there it goes on the map.
    const sheet = (MetreCanvas.sheet ??= document.createElement("canvas"));
    const pen = sheet.getContext("2d");
    const area = (opacity, draw) => {
      if (sheet.width !== width || sheet.height !== height) Object.assign(sheet, { width, height });
      pen.save();
      pen.clearRect(0, 0, width, height);
      pen.setTransform(sharp * scale, 0, 0, -sharp * scale, sharp * origin.x, sharp * origin.y);
      pen.lineCap = pen.lineJoin = "round";
      pen.imageSmoothingEnabled = false;
      draw(pen);
      pen.restore();
      this._ctx.save();
      this._ctx.setTransform(1, 0, 0, 1, 0, 0);
      this._ctx.globalAlpha = opacity;
      this._ctx.drawImage(sheet, 0, 0);
      this._ctx.restore();
    };
    this.paint(area, view, 1 / scale);
  },

  /** Paint again, for example after a slider has moved. */
  redraw() {
    if (this._map) this._redraw();
    return this;
  },
});
