// Walking over the streets: from the day shelter to all places at once, and the routes to one place.
// The first part is the same calculation as in the Python code (network.py).
"use strict";

/** How many places a set of bits holds. */
function countBits(bits) {
  let count = 0;
  for (; bits; bits &= bits - 1n) count++;
  return count;
}
const toBits = (numbers) => numbers.reduce((sum, nr) => sum | (1n << BigInt(nr)), 0n);

class WalkingNetwork {
  // A search for an alternative route stops after this number of partial walks. It is enough for every building within
  // 45 minutes. For places much farther away the map can show fewer routes, after at most a third of a second.
  static MAX_PARTIAL = 20_000;

  /**
   * `streets` are the arrays of data.js, `corner` is the corner that their coordinates start from. `schools` are the
   * points [x, y] of the schools and nurseries. A walk passes one when it comes within `buffer` metres.
   */
  constructor(streets, corner, schools, buffer) {
    const { junction_x, junction_y, first, second, length, points_between, dx, dy } = streets;
    Object.assign(this, { first, second, length, schools, buffer });
    this.junctions = junction_x.length;
    this.streetBits = new Map(Object.entries(streets.schools).map(([nr, passed]) => [Number(nr), toBits(passed)]));

    // The points of all streets in one array: x, y, x, y, ... Those of street s start at begin[s].
    const count = first.length;
    this.begin = new Uint32Array(count + 1);
    for (let s = 0; s < count; s++) this.begin[s + 1] = this.begin[s] + 2 * (points_between[s] + 2);
    this.points = new Float64Array(this.begin[count]);
    this.box = new Float64Array(4 * count); // xmin, ymin, xmax, ymax
    for (let s = 0, p = 0, t = 0; s < count; s++) {
      let [x, y] = [junction_x[first[s]], junction_y[first[s]]];
      const box = [x, y, x, y];
      const add = (px, py) => {
        [x, y] = [px, py];
        this.points[p++] = corner[0] + x / 10;
        this.points[p++] = corner[1] + y / 10;
        box[0] = Math.min(box[0], x);
        box[1] = Math.min(box[1], y);
        box[2] = Math.max(box[2], x);
        box[3] = Math.max(box[3], y);
      };
      add(x, y);
      for (let k = 0; k < points_between[s]; k++, t++) add(x + dx[t], y + dy[t]);
      add(junction_x[second[s]], junction_y[second[s]]);
      for (let k = 0; k < 4; k++) this.box[4 * s + k] = corner[k % 2] + box[k] / 10;
    }

    // The streets at every junction: those of junction j are at positions from[j] to from[j + 1].
    this.from = new Uint32Array(this.junctions + 1);
    for (let s = 0; s < count; s++) {
      this.from[first[s] + 1]++;
      this.from[second[s] + 1]++;
    }
    for (let j = 0; j < this.junctions; j++) this.from[j + 1] += this.from[j];
    const free = this.from.slice();
    this.streetAt = new Uint32Array(2 * count);
    this.neighbourAt = new Uint32Array(2 * count);
    for (let s = 0; s < count; s++) {
      this.streetAt[free[first[s]]] = s;
      this.neighbourAt[free[first[s]]++] = second[s];
      this.streetAt[free[second[s]]] = s;
      this.neighbourAt[free[second[s]]++] = first[s];
    }
  }

  /** The points [x, y] of a street, or of the part between two distances from its first end. */
  line(street, start = 0, end = Infinity) {
    const { points, begin } = this;
    const scale = this.metres(street) / this.length[street];
    const result = [];
    let walked = 0;
    for (let p = begin[street]; p + 2 < begin[street + 1]; p += 2) {
      const [x0, y0, x1, y1] = points.subarray(p, p + 4);
      const step = Math.hypot(x1 - x0, y1 - y0);
      const [a, b] = [Math.max(start * scale - walked, 0), Math.min(end * scale - walked, step)];
      if (a <= b && a <= step && b >= 0) {
        const at = (m) => (step ? [x0 + ((x1 - x0) * m) / step, y0 + ((y1 - y0) * m) / step] : [x0, y0]);
        if (!result.length) result.push(at(a));
        result.push(at(b));
      }
      walked += step;
    }
    return result;
  }

  /** The part of a street between two distances from its first end, in any order. */
  between(street, a, b) {
    return this.line(street, Math.min(a, b), Math.max(a, b));
  }

  /** Length of the drawn line. It differs a little from `length`, which is measured over the globe. */
  metres(street) {
    let sum = 0;
    for (let p = this.begin[street]; p + 2 < this.begin[street + 1]; p += 2) {
      sum += Math.hypot(this.points[p + 2] - this.points[p], this.points[p + 3] - this.points[p + 1]);
    }
    return sum;
  }

  /** The schools and nurseries within the buffer of a line, as bits. */
  bitsAlong(line) {
    return this.schools.reduce(
      (bits, point, nr) => (distanceToLine(point, line) <= this.buffer ? bits | (1n << BigInt(nr)) : bits),
      0n,
    );
  }

  /** Connects a point to the nearest point on the nearest street. */
  connect(x, y) {
    const { points, begin, box } = this;
    let best = { distance: Infinity };
    for (let s = 0; s < this.first.length; s++) {
      const outsideX = Math.max(box[4 * s] - x, 0, x - box[4 * s + 2]);
      const outsideY = Math.max(box[4 * s + 1] - y, 0, y - box[4 * s + 3]);
      if (outsideX ** 2 + outsideY ** 2 >= best.distance ** 2) continue;
      let walked = 0;
      for (let p = begin[s]; p + 2 < begin[s + 1]; p += 2) {
        const [sx, sy] = [points[p + 2] - points[p], points[p + 3] - points[p + 1]];
        const step = Math.hypot(sx, sy);
        const part = step ? Math.min(Math.max(((x - points[p]) * sx + (y - points[p + 1]) * sy) / step ** 2, 0), 1) : 0;
        const onStreet = [points[p] + part * sx, points[p + 1] + part * sy];
        const distance = Math.hypot(x - onStreet[0], y - onStreet[1]);
        if (distance < best.distance) best = { distance, street: s, metres: walked + part * step, onStreet };
        walked += step;
      }
    }
    const { street, metres, onStreet, distance: straight } = best;
    const along = (metres / this.metres(street)) * this.length[street];
    return {
      point: [x, y],
      onStreet, // the point on the street
      street,
      along, // m from the first end of the street to that point
      straight, // m in a straight line
      bits: this.streetBits.has(street)
        ? [[[x, y], onStreet], this.line(street, 0, along), this.line(street, along)].map((l) => this.bitsAlong(l))
        : [this.bitsAlong([[x, y], onStreet]), 0n, 0n],
    };
  }

  /** Both ends of the street of a connected point, as [junction, metres to it]. */
  ends({ street, along }) {
    return [
      [this.first[street], along],
      [this.second[street], this.length[street] - along],
    ];
  }

  /**
   * Dijkstra from both ends of a street to every junction: the distance, the junctions in the order of their distance,
   * and the street through which the shortest walk arrives (at the ends themselves: -1 for the first one, -2 for the
   * second one).
   */
  search(ends, length = this.length, limit = Infinity) {
    const { from, streetAt, neighbourAt } = this;
    const distance = new Float64Array(this.junctions).fill(Infinity);
    const via = new Int32Array(this.junctions);
    const done = new Uint8Array(this.junctions);
    const order = [];
    const queue = new Queue();
    const add = (junction, metres, through) => {
      if (metres >= distance[junction] || metres > limit) return;
      distance[junction] = metres;
      via[junction] = through;
      queue.add(metres, junction);
    };
    ends.forEach(([junction, metres], side) => add(junction, metres, -1 - side));
    for (let junction = queue.next(); junction >= 0; junction = queue.next()) {
      if (done[junction]) continue;
      done[junction] = 1;
      order.push(junction);
      for (let k = from[junction]; k < from[junction + 1]; k++) {
        if (!done[neighbourAt[k]]) add(neighbourAt[k], distance[junction] + length[streetAt[k]], streetAt[k]);
      }
    }
    return { distance, via, order };
  }

  /** All shortest walks that start at a point: the distance to every junction, and the schools along the walk to it. */
  walksFrom(x, y) {
    const start = this.connect(x, y);
    const tree = this.search(this.ends(start));
    const bits = new Array(this.junctions).fill(0n);
    const count = new Uint8Array(this.junctions);
    for (const junction of tree.order) {
      const street = tree.via[junction];
      if (street < 0) bits[junction] = start.bits[0] | start.bits[-street];
      else {
        const previous = this.first[street] === junction ? this.second[street] : this.first[street];
        bits[junction] = this.streetBits.has(street) ? bits[previous] | this.streetBits.get(street) : bits[previous];
      }
      count[junction] = countBits(bits[junction]);
    }
    return { start, ...tree, bits, count };
  }

  /**
   * Walking distance (walk_m, whole metres) and the number of schools along the walk (along_route) for all places, from
   * their street, the distance along it, and the straight distance to it.
   */
  measure({ start, distance, bits, count }, places) {
    const { street, along, straight } = places;
    const { first, second, length } = this;
    places.walk_m ??= new Uint32Array(street.length);
    places.along_route ??= new Uint8Array(street.length);
    const { walk_m, along_route } = places;
    const viaFirst = (i) => distance[first[street[i]]] + along[i];
    const viaSecond = (i) => distance[second[street[i]]] + length[street[i]] - along[i];
    for (let i = 0; i < street.length; i++) {
      const [a, b] = [viaFirst(i), viaSecond(i)];
      walk_m[i] = Math.round(start.straight + Math.min(a, b) + straight[i]);
      along_route[i] = count[a <= b ? first[street[i]] : second[street[i]]];
    }
    // Places with a school along the last piece of the walk
    places.lastPiece ??= new Map(
      Array.from(places.piece_place, (i, k) => [i, places.combinations[places.piece_combination[k]].map(toBits)]),
    );
    for (const [i, piece] of places.lastPiece) {
      const fromFirst = viaFirst(i) <= viaSecond(i);
      const junction = fromFirst ? first[street[i]] : second[street[i]];
      along_route[i] = countBits(bits[junction] | piece[0] | piece[fromFirst ? 1 : 2]);
    }
    // In the street of the start itself there is no junction in between.
    for (let i = street.indexOf(start.street); i >= 0; i = street.indexOf(start.street, i + 1)) {
      const direct = Math.abs(along[i] - start.along);
      if (direct >= Math.min(viaFirst(i), viaSecond(i))) continue;
      walk_m[i] = Math.round(start.straight + direct + straight[i]);
      const bits = this.bitsAlong(this.between(start.street, along[i], start.along));
      along_route[i] = countBits(start.bits[0] | bits | (places.lastPiece.get(i)?.[0] ?? 0n));
    }
  }

  /** The shortest distance to a connected place over a junction, in metres between the two points on the street. */
  shortest(walks, place) {
    return Math.min(...this.ends(place).map(([junction, metres]) => walks.distance[junction] + metres));
  }

  /**
   * The shortest walk to a place and alternatives for it, as { metres, line, bits }. `place` has point, street, along,
   * straight and bits, as connect() returns them.
   *
   * These are the k shortest paths with limited overlap (MultiPass) from Chondrogiannis et al. 2020,
   * doi 10.1007/s00778-020-00604-x. An alternative shares at most a part `theta` with every route found before it, where
   * a parallel path within `overlapDistance` counts as shared, and is at most `detour` times as long as the first.
   */
  routes(walks, place, { count, theta, overlapDistance, detour }) {
    const { start } = walks;
    const complete = ({ line, metres, bits }) => ({
      line: [start.point, ...line, place.point],
      metres: start.straight + metres + place.straight,
      bits: start.bits[0] | bits | place.bits[0],
    });
    const shortest = this.shortest(walks, place);
    const direct = Math.abs(place.along - start.along);
    if (place.street === start.street && direct <= shortest) {
      const line = this.between(place.street, start.along, place.along);
      const bits = this.bitsAlong(line);
      return [complete({ line: start.along <= place.along ? line : line.reverse(), metres: direct, bits })];
    }

    // Only junctions and streets that can lie on a walk that is short enough. Nobody walks past the place or the start.
    const limit = detour * shortest + 1e-6;
    const { distance: rest } = this.search(this.ends(place), this.length, limit);
    const possible = (junction) => walks.distance[junction] + rest[junction] <= limit;
    const streets = [];
    for (let s = 0; s < this.first.length; s++) {
      if (possible(this.first[s]) && possible(this.second[s]) && s !== start.street && s !== place.street) {
        streets.push(s);
      }
    }

    const found = [];
    const earlier = []; // what counts as shared with every route found before
    for (;;) {
      const route = this.nextRoute(start, place, streets, rest, limit, earlier);
      if (!route) break;
      found.push(route);
      if (found.length === count) break;
      const surroundings = new Surroundings(route.line, overlapDistance);
      const shared = new Float64Array(this.first.length).fill(Infinity);
      for (const s of streets) shared[s] = surroundings.metresInside(this.line(s), this.box.subarray(4 * s, 4 * s + 4));
      const [atStart, atEnd] = [start, place].map((p) =>
        [0, 1].map((side) => surroundings.metresInside(this.endPiece(p, side))),
      );
      const most = theta * route.metres;
      const least = this.search(
        this.ends(place).map(([junction], side) => [junction, atEnd[side]]),
        shared,
        most,
      ).distance;
      earlier.push({ shared, atStart, atEnd, most, least });
    }
    return found.map(complete);
  }

  /** The schools and nurseries along any of the routes to a place, as bits. The routes are only computed when one of them
   *  can pass a school. */
  schoolsAlongRoutes(walks, place, settings) {
    const { start, distance } = walks;
    const ends = [...start.bits.slice(1), ...place.bits.slice(1)];
    const limit = settings.detour * this.shortest(walks, place) + 1e-6;
    const { distance: rest } = this.search(this.ends(place), this.length, limit);
    const possible = [...this.streetBits.keys()].some((s) => {
      const [a, b] = [this.first[s], this.second[s]];
      return Math.min(distance[a] + rest[b], distance[b] + rest[a]) + this.length[s] <= limit;
    });
    if (possible || ends.some((bits) => bits) || place.street === start.street) {
      return this.routes(walks, place, settings).reduce((all, { bits }) => all | bits, 0n);
    }
    return start.bits[0] | place.bits[0];
  }

  /** The part of its street from a connected point to the first (0) or the second (1) end. */
  endPiece({ street, along }, side) {
    return side ? this.line(street, along) : this.line(street, 0, along).reverse();
  }

  /**
   * One pass of MultiPass: the shortest walk that shares little enough with every route in `earlier`, or null if there
   * is none. A partial walk is dropped when it cannot reach the place within the limits (`rest` and `least` are the
   * least it still needs), or when another walk to the same junction is no longer and shares no more.
   */
  nextRoute(start, place, streets, rest, limit, earlier) {
    const allowed = new Uint8Array(this.first.length);
    for (const s of streets) allowed[s] = 1;
    const GOAL = this.junctions; // the place itself, after the last junction
    const at = new Map(); // the partial walks to every junction
    const partial = [];
    const queue = new Queue();
    const add = (junction, metres, shared, through, previous) => {
      const total = metres + (junction === GOAL ? 0 : rest[junction]);
      if (total > limit) return;
      if (earlier.some(({ least, most }, i) => shared[i] + (junction === GOAL ? 0 : least[junction]) > most)) return;
      if (!at.has(junction)) at.set(junction, []);
      const here = at.get(junction);
      if (here.some((walk) => walk.metres <= metres && walk.shared.every((v, i) => v <= shared[i]))) return;
      const walk = { junction, metres, shared, through, previous };
      here.push(walk);
      queue.add(total, partial.push(walk) - 1);
    };
    this.ends(start).forEach(([junction, metres], side) => {
      add(
        junction,
        metres,
        earlier.map(({ atStart }) => atStart[side]),
        side,
        null,
      );
    });
    const ends = this.ends(place);
    for (let nr = queue.next(); nr >= 0; nr = queue.next()) {
      const walk = partial[nr];
      if (walk.junction === GOAL) return { metres: walk.metres, ...this.trace(walk, start, place) };
      ends.forEach(([junction, metres], side) => {
        if (junction !== walk.junction) return;
        add(
          GOAL,
          walk.metres + metres,
          earlier.map(({ atEnd }, i) => walk.shared[i] + atEnd[side]),
          side,
          walk,
        );
      });
      for (let k = this.from[walk.junction]; k < this.from[walk.junction + 1]; k++) {
        const s = this.streetAt[k];
        if (!allowed[s]) continue;
        add(
          this.neighbourAt[k],
          walk.metres + this.length[s],
          earlier.map((route, i) => walk.shared[i] + route.shared[s]),
          s,
          walk,
        );
      }
      if (partial.length > WalkingNetwork.MAX_PARTIAL) return null;
    }
    return null;
  }

  /** The line of a walk that nextRoute() found, from the street of the start to the street of the place, and the schools
   *  and nurseries along it. */
  trace(walk, start, place) {
    const pieces = [this.endPiece(place, walk.through).reverse()];
    let bits = place.bits[walk.through + 1];
    for (walk = walk.previous; walk.previous; walk = walk.previous) {
      const street = walk.through;
      const line = this.line(street);
      const forward = this.second[street] === walk.junction && this.first[street] === walk.previous.junction;
      pieces.push(forward ? line : line.reverse());
      bits |= this.streetBits.get(street) ?? 0n;
    }
    pieces.push(this.endPiece(start, walk.through));
    return { line: pieces.reverse().flat(), bits: bits | start.bits[walk.through + 1] };
  }
}

function distanceToLine([x, y], line) {
  let shortest = Infinity;
  for (let k = 1; k < line.length; k++) {
    const [[x0, y0], [x1, y1]] = [line[k - 1], line[k]];
    const square = (x1 - x0) ** 2 + (y1 - y0) ** 2;
    const part = square ? Math.min(Math.max(((x - x0) * (x1 - x0) + (y - y0) * (y1 - y0)) / square, 0), 1) : 0;
    shortest = Math.min(shortest, Math.hypot(x - x0 - part * (x1 - x0), y - y0 - part * (y1 - y0)));
  }
  return shortest;
}

/** Points on a line, at most `step` metres apart, as [x, y, metres of line that the point stands for]. */
function* pointsOn(line, step) {
  for (let k = 1; k < line.length; k++) {
    const [[x0, y0], [x1, y1]] = [line[k - 1], line[k]];
    const metres = Math.hypot(x1 - x0, y1 - y0);
    const count = Math.ceil(metres / step);
    for (let i = 0; i < count; i++) {
      const part = (i + 0.5) / count;
      yield [x0 + part * (x1 - x0), y0 + part * (y1 - y0), metres / count];
    }
  }
}

/** The surroundings of a line. Lines are compared by a point every few metres, sorted into squares. */
class Surroundings {
  static STEP = 5; // m

  constructor(line, distance) {
    this.distance = distance;
    this.squares = new Map();
    this.box = [Infinity, Infinity, -Infinity, -Infinity];
    for (const [x, y] of pointsOn(line, Surroundings.STEP)) {
      const square = this.square(x, y);
      if (!this.squares.has(square)) this.squares.set(square, []);
      this.squares.get(square).push([x, y]);
      this.box = [
        Math.min(this.box[0], x),
        Math.min(this.box[1], y),
        Math.max(this.box[2], x),
        Math.max(this.box[3], y),
      ];
    }
  }

  square(x, y) {
    return Math.floor(x / this.distance) * 1e6 + Math.floor(y / this.distance);
  }

  /** How many metres of a line lie within the surroundings. `box` is the box around the line: a quick way to a no. */
  metresInside(line, box = [-Infinity, -Infinity, Infinity, Infinity]) {
    const [x0, y0, x1, y1] = this.box;
    const d = this.distance;
    if (box[0] > x1 + d || box[1] > y1 + d || box[2] < x0 - d || box[3] < y0 - d) return 0;
    let sum = 0;
    for (const [x, y, metres] of pointsOn(line, Surroundings.STEP)) if (this.isClose(x, y)) sum += metres;
    return sum;
  }

  isClose(x, y) {
    const d = this.distance;
    for (let i = -1; i <= 1; i++) {
      for (let j = -1; j <= 1; j++) {
        const points = this.squares.get(this.square(x + i * d, y + j * d));
        if (points?.some(([px, py]) => (px - x) ** 2 + (py - y) ** 2 <= d ** 2)) return true;
      }
    }
    return false;
  }
}

/** Numbers that wait for their turn; `next` takes out the one with the fewest metres (a binary heap). */
class Queue {
  metres = [];
  numbers = [];

  add(metres, number) {
    let place = this.metres.length;
    while (place) {
      const above = (place - 1) >> 1;
      if (this.metres[above] <= metres) break;
      this.metres[place] = this.metres[above];
      this.numbers[place] = this.numbers[above];
      place = above;
    }
    this.metres[place] = metres;
    this.numbers[place] = number;
  }

  next() {
    if (!this.metres.length) return -1;
    const result = this.numbers[0];
    const metres = this.metres.pop();
    const number = this.numbers.pop();
    const count = this.metres.length;
    if (count) {
      let place = 0;
      for (let below = 1; below < count; below = 2 * place + 1) {
        if (below + 1 < count && this.metres[below + 1] < this.metres[below]) below++;
        if (this.metres[below] >= metres) break;
        this.metres[place] = this.metres[below];
        this.numbers[place] = this.numbers[below];
        place = below;
      }
      this.metres[place] = metres;
      this.numbers[place] = number;
    }
    return result;
  }
}
