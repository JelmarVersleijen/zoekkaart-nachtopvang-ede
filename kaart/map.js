// The map and the panel. What a requirement means is in criteria.js, how walks are computed in walking.js, and how the
// distances are drawn in areas.js.
"use strict";

(async () => {
  const COLOUR = {
    pass: "#257de0",
    fail: "#8b95a3",
    school: "#f47230",
    play: "#00b894",
    light: "#f2b600",
    ink: "#14233a",
  };
  // The ground within the distance of a slider: its colour, and that of the edge
  const TINT = {
    home: ["#a9b3c1", "#4b5a70"],
    school: ["#f9b794", "#d9541a"],
    play: ["#8fdcca", "#008f73"],
  };
  const TINT_OPACITY = 0.45;
  const ZOOM_CLOSE = 11; // from this zoom level on there is room for thin edges and exact distances
  const BACKGROUNDS = {
    map: { url: "https://service.pdok.nl/kadaster/brt-achtergrondkaart/wmts/v2_0/grijs/EPSG:28992/{z}/{x}/{y}.png" },
    photo: {
      url: "https://service.pdok.nl/hwh/luchtfotorgb/wmts/v1_0/Actueel_orthoHR/EPSG:28992/{z}/{x}/{y}.jpeg",
      attribution: "foto: Beeldmateriaal.nl",
    },
  };
  const GROUPS = [
    { id: "municipality", title: "Eisen van de gemeente" },
    {
      id: "children",
      title: "Kinderen",
      note: "De gemeente noemt een school of kinderopvang dichtbij niet wenselijk, maar geeft geen getal.",
    },
    {
      id: "surroundings",
      title: "Omgeving",
      note: "De gemeente vraagt om goede doorzichten, maar geeft hier geen getallen.",
    },
  ];

  const find = (id) => document.getElementById(id);
  const narrow = window.matchMedia("(max-width: 760px)"); // as in style.css
  const make = (tag, properties = {}, ...children) => {
    const el = Object.assign(document.createElement(tag), properties);
    el.append(...children);
    return el;
  };

  try {
    await unpack(DATA);
  } catch (error) {
    find("count-text").textContent =
      "Deze browser is te oud voor de kaart. Probeer een nieuwe versie van Chrome, Edge, Firefox of Safari.";
    throw error;
  }

  const { buildings, cells } = DATA;
  let settings = fromText(location.hash.slice(1));
  const network = new WalkingNetwork(DATA.streets, DATA.corner, DATA.schools, DATA.route.buffer);
  let walks; // all walks from the day shelter
  function updateWalks() {
    const [x, y] = settings.shelter ?? DATA.dayShelter;
    if (walks && walks.start.point[0] === x && walks.start.point[1] === y) return;
    walks = network.walksFrom(x, y);
    network.measure(walks, buildings);
    network.measure(walks, cells);
    buildings.along_routes = new Int8Array(buildings.point.length).fill(-1); // not known yet
  }
  updateWalks();
  let failed = shortfalls(settings); // for every building, or for every zone, whichever the map shows
  let chosen = null; // { kind: "buildings" or "zones", nr }
  let routes = []; // from the day shelter to the chosen place
  let dragging = false; // the day shelter

  // ---------------------------------------------------------------- map

  // The Dutch national grid. Coordinates are metres, written as [y, x], and the scale fits the tiles of PDOK.
  const RD = L.extend({}, L.CRS, {
    code: "EPSG:28992",
    projection: L.extend({}, L.Projection.LonLat, {
      bounds: L.bounds([-285401.92, 22598.08], [595401.92, 903401.92]),
    }),
    transformation: new L.Transformation(1, 285401.92, -1, 903401.92),
    scale: (zoom) => 2 ** zoom / 3440.64,
    zoom: (scale) => Math.log2(3440.64 * scale),
    distance: (a, b) => Math.hypot(a.lng - b.lng, a.lat - b.lat),
  });

  const { size, rows, columns, runs } = cells;
  const [WEST, SOUTH] = DATA.corner;
  const [WIDTH, HEIGHT] = [columns * size, rows * size];
  const [EAST, NORTH] = [WEST + WIDTH, SOUTH + HEIGHT];

  const map = L.map("map", {
    crs: RD,
    minZoom: 6,
    maxZoom: 14,
    maxBounds: [
      [SOUTH - 3000, WEST - 3000],
      [NORTH + 3000, EAST + 3000],
    ],
    zoomControl: false,
    attributionControl: false,
    wheelPxPerZoomLevel: 120, // one level per notch of the mouse wheel
  });
  L.control.zoom({ zoomInTitle: "Inzoomen", zoomOutTitle: "Uitzoomen" }).addTo(map);
  L.control
    .attribution({ prefix: '<a href="https://leafletjs.com">Leaflet</a>' })
    .addAttribution('Kadaster, CBS, <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap</a>')
    .addTo(map);
  L.control.scale({ imperial: false, position: "bottomright" }).addTo(map);
  const isShown = (layer) => map.hasLayer(layer);
  const show = (layer, visible) => {
    if (visible !== isShown(layer)) map[visible ? "addLayer" : "removeLayer"](layer);
  };
  /** A layer of the page between the others. Clicks go through it to what lies below. */
  const makePane = (name, zIndex) => Object.assign(map.createPane(name).style, { zIndex, pointerEvents: "none" });
  makePane("homes", 300); // these three below the zones and the buildings, which Leaflet has at 400
  makePane("distances", 301);
  makePane("light", 302);
  makePane("above", 450); // places for children, routes and the chosen place
  makePane("candidates", 610); // above the day shelter, at 600

  const tiles = Object.fromEntries(
    Object.entries(BACKGROUNDS).map(([name, { url, attribution }]) => [name, L.tileLayer(url, { attribution })]),
  );
  tiles.map.addTo(map);
  // A coarser map below the tiles, for use without internet
  const [x0, y0, x1, y1] = DATA.background;
  L.imageOverlay(
    find("background").src,
    [
      [y0, x0],
      [y1, x1],
    ],
    { pane: "tilePane", zIndex: 0 },
  ).addTo(map);

  // ---------------------------------------------------------------- zones

  const cellNumbers = new Uint32Array(cells.street.length); // position in the grid of every cell in the municipality
  const cellAt = new Int32Array(rows * columns).fill(-1); // and the other way around
  for (let r = 0, i = 0; r < runs.length; r += 2) {
    for (let k = 0; k < runs[r + 1]; k++, i++) {
      cellNumbers[i] = runs[r] + k;
      cellAt[cellNumbers[i]] = i;
    }
  }
  /** The south-west corner of a cell. */
  const cellCorner = (nr) => [
    WEST + (cellNumbers[nr] % columns) * size,
    NORTH - (Math.floor(cellNumbers[nr] / columns) + 1) * size,
  ];

  // A canvas with one pixel per cell, which the browser enlarges
  const makeGrid = () => make("canvas", { width: columns, height: rows, className: "grid" });
  const image = new ImageData(columns, rows);
  const pixels = new Uint32Array(image.data.buffer); // red, green, blue and opacity of a pixel as one number
  const asPixel = (red, green, blue, opacity) => new Uint32Array(new Uint8Array([red, green, blue, opacity]).buffer)[0];
  /** Gives the cells for which `test` is true a colour, and leaves the others transparent. */
  function colourGrid(grid, colour, test) {
    for (let i = 0; i < cellNumbers.length; i++) pixels[cellNumbers[i]] = test(i) ? colour : 0;
    grid.getContext("2d").putImageData(image, 0, 0);
  }

  const zoneGrid = makeGrid();
  const BLUE = asPixel(37, 125, 224, 150);
  const drawZones = () => colourGrid(zoneGrid, BLUE, (i) => !failed[i]);
  const zoneLayer = L.svgOverlay(zoneGrid, [
    [SOUTH, WEST],
    [NORTH, EAST],
  ]);

  // ---------------------------------------------------------------- buildings

  /** Outline and holes as [y, x]. In the data every point is relative to the point before it, in decimetres. */
  const toShape = (rings) =>
    rings.map((ring) => {
      const points = [];
      for (let k = 0, x = 0, y = 0; k < ring.length; k += 2) {
        x += ring[k];
        y += ring[k + 1];
        points.push([SOUTH + y / 10, WEST + x / 10]);
      }
      return points;
    });

  const shapes = buildings.shape.map(toShape);
  /** A canvas that can draw a white line around a building, which keeps neighbours apart. */
  const BuildingCanvas = L.Canvas.extend({
    _fillStroke(pen, building) {
      const { apart, weight } = building.options;
      if (apart) Object.assign(pen, { globalAlpha: 1, strokeStyle: "#fff", lineWidth: weight + 2, lineJoin: "round" });
      if (apart) pen.stroke();
      L.Canvas.prototype._fillStroke.call(this, pen, building);
    },
  });
  const canvas = new BuildingCanvas({ tolerance: 4, padding: 0.3 });
  const polygons = shapes.map((shape, nr) =>
    L.polygon(shape, { renderer: canvas, bubblingMouseEvents: false, fillOpacity: 0.75 }).on("click", () =>
      choose({ kind: "buildings", nr }),
    ),
  );
  const buildingLayer = L.layerGroup(polygons);

  /** On the small scales the buildings that meet everything are drawn larger and on top, so that they stay visible. */
  function colourBuildings() {
    if (!isShown(buildingLayer)) return;
    const close = map.getZoom() >= ZOOM_CLOSE;
    polygons.forEach((polygon, i) => {
      const meets = !failed[i];
      const colour = meets ? COLOUR.pass : COLOUR.fail;
      const larger = meets && !close;
      polygon.setStyle({ fillColor: colour, color: close ? "#fff" : colour, weight: larger ? 4 : 1, apart: larger });
      if (meets) polygon.bringToFront();
    });
  }

  // ---------------------------------------------------------------- distances and light poles

  const fromCorner = (points) => points.map(([x, y]) => [x - WEST, y - SOUTH]);
  const schools = [...new Map(DATA.schools.map((point) => [String(point), point])).values()]; // one per address
  const outlines = {
    homes: Outlines.fromSteps(DATA.homes, DATA.outlineStep),
    schools: Outlines.fromPoints(fromCorner(schools)),
    playPlaces: Outlines.fromSteps(DATA.playPlaces, DATA.outlineStep),
    lightPoles: Outlines.fromSteps(DATA.lightPoles, DATA.outlineStep),
  };
  const homeGrid = makeGrid(); // the cells that are too close to a home, for the small scales
  const fullGrid = makeGrid(); // the cells of which every part is too close, see `reach` in areas.js
  const mixedGrid = makeGrid();
  colourGrid(mixedGrid, asPixel(0, 0, 0, 255), (i) => cells.mixed_use[i]);

  // Walking distances with an empty edge around the grid, for the line around everything within the walking time
  const walkGrid = new Float32Array((rows + 2) * (columns + 2)).fill(Infinity);
  const inWalkGrid = cellNumbers.map((nr) => (Math.floor(nr / columns) + 1) * (columns + 2) + (nr % columns) + 1);
  const walkLayer = L.layerGroup();
  function drawWalkLimit() {
    walkLayer.clearLayers();
    if (!settings.walk) return;
    cells.walk_m.forEach((metres, i) => (walkGrid[inWalkGrid[i]] = metres));
    const limit = settings.walk * DATA.metresPerMinute;
    const points = contour(walkGrid, columns + 2, limit)
      .filter((line) => line.length > 12) // without the spots of only a few cells
      .map((line) => line.map(([column, row]) => [NORTH - (row - 0.5) * size, WEST + (column - 0.5) * size]));
    for (const style of [{ color: "#fff", weight: 5, opacity: 0.8 }, { weight: 2 }]) {
      walkLayer.addLayer(L.polygon([points], { ...thin, lineJoin: "round", ...style }));
    }
  }

  /** The distance to homes that the map shows, in metres. */
  const homeDistance = () => (settings.home === MUNICIPALITY ? DATA.required.home : settings.home);
  /** Of the routes on the map the ones that count for the requirement. */
  const countingRoutes = () => (allRoutesCount() ? routes : routes.slice(0, 1));

  function drawGrid(pen, grid) {
    pen.save();
    pen.scale(1, -1); // the first row is in the north
    pen.drawImage(grid, 0, -HEIGHT, WIDTH, HEIGHT);
    pen.restore();
  }

  /** Draws an area: first everything a little wider in the colour of the edge, and then the area itself on top of it. */
  function tint(pen, [colour, edge], pixel, draw) {
    pen.strokeStyle = pen.fillStyle = edge;
    draw(1.5 * pixel);
    pen.strokeStyle = pen.fillStyle = colour;
    draw(0);
  }

  function paintHomes(area, box, pixel) {
    const distance = homeDistance();
    if (map.getZoom() < ZOOM_CLOSE) return area(TINT_OPACITY, (pen) => drawGrid(pen, homeGrid));
    area(TINT_OPACITY, (pen) => {
      tint(pen, TINT.home, pixel, (edge) => outlines.homes.draw(pen, box, distance, edge));
      drawGrid(pen, fullGrid);
      if (settings.home !== MUNICIPALITY) return;
      // No distance in a mixed-use area. Its edge is only known per cell, so it fades instead of showing steps.
      pen.globalCompositeOperation = "destination-out";
      pen.imageSmoothingEnabled = true;
      drawGrid(pen, mixedGrid);
    });
  }

  function paintDistances(area, box, pixel) {
    const around = (shapes, distance, colours) =>
      area(TINT_OPACITY, (pen) => tint(pen, colours, pixel, (edge) => shapes.draw(pen, box, distance, edge)));
    if (settings.school) around(outlines.schools, settings.school, TINT.school);
    if (settings.play) around(outlines.playPlaces, settings.play, TINT.play);
    if (!settings.route || !chosen) return;
    area(TINT_OPACITY, (pen) =>
      tint(pen, TINT.school, pixel, (edge) => {
        pen.lineWidth = 2 * (DATA.route.buffer + edge);
        for (const { line } of countingRoutes()) {
          pen.beginPath();
          for (const [x, y] of fromCorner(line)) pen.lineTo(x, y);
          pen.stroke();
        }
      }),
    );
  }

  // The homes have a canvas of their own, because drawing them takes the most time.
  const homeLayer = new MetreCanvas(DATA.corner, paintHomes, { pane: "homes" });
  const distanceLayer = new MetreCanvas(DATA.corner, paintDistances, { pane: "distances" });

  const drawn = {};
  /** Whether part of the map has to be drawn again, because its values are not those of the last time. */
  function isNew(part, ...values) {
    const now = JSON.stringify(values);
    if (drawn[part] === now) return false;
    drawn[part] = now;
    return true;
  }

  function updateDistances() {
    const { walk, home, school, play, route, distances } = settings;
    if (isNew("walk", walk, walks.start.point)) drawWalkLimit();
    if (isNew("homes", home)) {
      const [mixed, limit, diagonal] = [home === MUNICIPALITY, homeDistance(), Math.SQRT2 * size];
      const colour = asPixel(...TINT.home[0].match(/\w\w/g).map((hex) => parseInt(hex, 16)), 255);
      colourGrid(homeGrid, colour, (i) => cells.home_m[i] < limit && !(mixed && cells.mixed_use[i]));
      colourGrid(fullGrid, colour, (i) => cells.home_m[i] + diagonal < limit);
      homeLayer.redraw();
    }
    const lengths = routes.map(({ metres }) => metres);
    if (isNew("distances", school, play, route && [chosen, lengths])) distanceLayer.redraw();
    show(walkLayer, distances);
    show(homeLayer, distances && Boolean(homeDistance()));
    show(distanceLayer, distances);
  }

  const lightLayer = new MetreCanvas(
    DATA.corner,
    (area, box, pixel) => {
      const dots = (colour, distance) => (pen) => {
        pen.strokeStyle = colour;
        outlines.lightPoles.draw(pen, box, distance);
      };
      area(0.35, dots(COLOUR.light, DATA.lightRange));
      if (map.getZoom() < ZOOM_CLOSE) return;
      area(1, dots(COLOUR.ink, 2.8 * pixel));
      area(1, dots(COLOUR.light, 1.8 * pixel));
    },
    { pane: "light" },
  );

  // ---------------------------------------------------------------- on top

  const lines = L.svg({ pane: "above" });
  const makeDots = (points, colour) =>
    L.layerGroup(
      points.map(([x, y]) =>
        L.circleMarker([y, x], {
          renderer: lines,
          interactive: false,
          radius: 5,
          weight: 1.5,
          color: "#fff",
          fillColor: colour,
          fillOpacity: 1,
        }),
      ),
    );
  const childPlaces = [
    {
      name: "een school of kinderopvang",
      colour: COLOUR.school,
      tint: TINT.school,
      layer: makeDots(schools, COLOUR.school),
      distance: "school",
      criteria: ["school", "route"],
    },
    {
      name: "een speelplek",
      colour: COLOUR.play,
      tint: TINT.play,
      layer: makeDots(DATA.playPlaces.centre, COLOUR.play),
      distance: "play",
      criteria: ["play"],
    },
  ];
  /** Smaller dots on the small scales, so that they do not cover the map. */
  function scaleDots() {
    const radius = Math.min(Math.max(map.getZoom() - 6, 2.5), 6);
    for (const { layer } of childPlaces) layer.eachLayer((dot) => dot.setStyle({ radius, weight: radius / 4 }));
  }
  const thin = { renderer: lines, interactive: false, fill: false, color: COLOUR.ink };
  L.polygon(DATA.border.map(toShape), { ...thin, weight: 1 }).addTo(map);
  const circleLayer = L.layerGroup().addTo(map);
  const routeLayer = L.layerGroup().addTo(map);
  const outlineLayer = L.layerGroup().addTo(map);

  const shelter = L.marker([0, 0], {
    draggable: true,
    autoPan: true,
    keyboard: false, // the card of a place has a button that does the same
    title: "Versleep de dagopvang",
    icon: L.divIcon({ className: "shelter", html: "<b></b><span></span>", iconSize: null }),
  }).addTo(map);
  shelter.on("dragstart", () => (dragging = true));
  shelter.on("dragend", () => {
    dragging = false;
    change({});
  });
  shelter.on("drag", () => {
    const { lng, lat } = shelter.getLatLng();
    change({ shelter: [Math.round(lng), Math.round(lat)] });
  });
  function updateShelter() {
    const [x, y] = settings.shelter ?? DATA.dayShelter;
    if (!dragging) shelter.setLatLng([y, x]);
    shelter.getElement().lastChild.textContent = settings.shelter ? "Dagopvang, verplaatst" : "Dagopvang";
    find("shelter-text").textContent = settings.shelter
      ? "De dagopvang is verplaatst."
      : "De dagopvang is op de kaart te verslepen.";
    find("shelter-reset").hidden = !settings.shelter;
  }

  // ---------------------------------------------------------------- layers that can be switched on and off

  /** A button with an i that opens and closes a box with an explanation. */
  function makeInfoButton(box, title, label = title) {
    const button = make("button", { type: "button", className: "info-button", textContent: "i", title });
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-controls", box.id);
    button.setAttribute("aria-expanded", false);
    button.addEventListener("click", () => {
      box.hidden = !box.hidden;
      button.setAttribute("aria-expanded", !box.hidden);
    });
    return button;
  }

  /** The same with a new box, for the explanation, the sources and the method of a requirement or a layer. */
  function makeInfo({ id, title, info, sources = [], method }) {
    const box = make("div", { className: "info", id: `info-${id}`, hidden: true });
    box.append(...info.map((text) => make("p", { textContent: text })));
    const addList = (heading, ...items) =>
      box.append(make("p", { className: "sources", textContent: heading }), make("ul", {}, ...items));
    if (sources.length) addList("Gebruikte gegevens", ...sources.map((text) => make("li", { textContent: text })));
    if (method) {
      const link = make("a", { href: method.doi, target: "_blank", rel: "noopener", textContent: method.doi });
      const journal = make("cite", { textContent: method.journal });
      addList("Methode", make("li", { lang: "en" }, method.authors, method.title, journal, method.pages, link));
    }
    const text = "Uitleg en gebruikte gegevens";
    return [makeInfoButton(box, text, `${text}: ${title}`), box];
  }

  const layerChecks = {};
  for (const layer of LAYERS) {
    const check = make("input", { type: "checkbox", id: `show-${layer.id}` });
    const [button, box] = makeInfo(layer);
    const label = make("label", {}, check, layer.title);
    find("layers").append(make("div", { className: "layer", id: `layer-${layer.id}` }, label, button), box);
    layerChecks[layer.id] = check;
  }
  layerChecks.distances.addEventListener("change", (e) => change({ distances: e.target.checked }));
  layerChecks.light.addEventListener("change", (e) => change({ light: e.target.checked }));
  // A phone starts with a map without the boxes on it.
  if (narrow.matches) for (const box of document.querySelectorAll(".mapspace details")) box.open = false;

  // The candidate locations of the municipality. This layer only shows where they are: the same mark for all of them, and
  // a click goes to the building or zone below.
  const candidateList = make("div", { className: "candidate-list", id: "candidate-list", hidden: true });
  const listButton = make("button", { type: "button", className: "expand", title: "Kies per locatie" });
  listButton.setAttribute("aria-label", "Kies per locatie");
  listButton.setAttribute("aria-controls", candidateList.id);
  const openList = (open) => {
    candidateList.hidden = !open;
    listButton.setAttribute("aria-expanded", open);
  };
  openList(false);
  listButton.addEventListener("click", () => openList(candidateList.hidden));
  find("layer-candidates").append(listButton);
  find("layers").append(candidateList);

  const candidates = DATA.candidates.map(({ nr, name, point: [x, y] }) => {
    const label = make("span", { textContent: name });
    const icon = L.divIcon({ className: "candidate", html: make("div", {}, make("i"), label), iconSize: null });
    const marker = L.marker([y, x], { icon, pane: "candidates", interactive: false, keyboard: false });
    const check = make("input", { type: "checkbox" });
    check.addEventListener("change", () =>
      change({ candidates: candidates.filter((c) => c.check.checked).map((c) => c.nr) }),
    );
    const row = make("label", {}, check, name);
    const point = ({ type }) => {
      const on = type === "pointerenter" || (type === "focusin" && check.matches(":focus-visible"));
      marker.getElement()?.classList.toggle("pointed-at", on);
    };
    for (const type of ["pointerenter", "pointerleave", "focusin", "focusout"]) row.addEventListener(type, point);
    candidateList.append(row);
    return { nr, label, marker, check };
  });
  layerChecks.candidates.addEventListener("change", () => {
    const all = candidates.map((c) => c.nr);
    change({ candidates: settings.candidates.length < all.length ? all : [] });
  });

  function updateLayers() {
    layerChecks.distances.checked = settings.distances;
    layerChecks.light.checked = settings.light;
    show(lightLayer, settings.light);
    for (const { nr, marker, check } of candidates) {
      check.checked = settings.candidates.includes(nr);
      show(marker, check.checked);
    }
    const all = layerChecks.candidates;
    all.checked = settings.candidates.length === candidates.length;
    all.indeterminate = !all.checked && settings.candidates.length > 0;
    placeNames();
  }

  /** Puts the name of every candidate location next to its mark, where it covers no other mark, no other name and not the
   *  day shelter, and if possible within the view. Without room there is only the mark, and the name appears after zooming
   *  in. */
  function placeNames() {
    const shelterElement = shelter.getElement(); // there is none yet while the map is starting
    const shown = candidates.filter(({ marker }) => isShown(marker));
    if (dragging || !shelterElement) return;
    if (!shown.length) return shelterElement.classList.remove("to-left");
    const makeBox = ({ x, y }, left, top, width, height) => ({
      x0: x + left,
      y0: y + top,
      x1: x + left + width,
      y1: y + top + height,
    });
    const isFree = (a, taken) => taken.every((b) => a.x1 <= b.x0 || b.x1 <= a.x0 || a.y1 <= b.y0 || b.y1 <= a.y0);
    const screen = L.bounds(map.containerPointToLayerPoint([0, 0]), map.containerPointToLayerPoint(map.getSize()));
    const isInView = ({ x0, y0, x1, y1 }) =>
      screen.contains([
        [x0, y0],
        [x1, y1],
      ]);
    const position = (marker) => map.latLngToLayerPoint(marker.getLatLng());
    const marks = shown.map(({ marker }) => makeBox(position(marker), -8, -8, 16, 16));

    // The label of the day shelter goes to the side with the fewest marks.
    const { offsetWidth } = shelterElement;
    const [right, left] = [-12, 12 - offsetWidth].map((x) => makeBox(position(shelter), x, -12, offsetWidth, 24));
    const covered = (box) => marks.filter((mark) => !isFree(box, [mark])).length;
    const toLeft = covered(left) < covered(right);
    shelterElement.classList.toggle("to-left", toLeft);

    const taken = [...marks, toLeft ? left : right];
    for (const { marker, label } of shown) {
      const [width, height] = [label.offsetWidth, label.offsetHeight];
      const positions = [
        [11, -height / 2],
        [-11 - width, -height / 2],
        [-width / 2, -10 - height],
        [-width / 2, 10],
        [6, -6 - height],
        [6, 6],
        [-6 - width, -6 - height],
        [-6 - width, 6],
      ];
      const boxAt = ([x, y]) => makeBox(position(marker), x, y, width, height);
      const free = positions.filter((p) => isFree(boxAt(p), taken));
      const best = free.find((p) => isInView(boxAt(p))) ?? free[0];
      label.classList.toggle("no-room", !best);
      label.style.translate = (best ?? positions[0]).map((v) => `${Math.round(v)}px`).join(" ");
      if (best) taken.push(boxAt(best));
    }
  }

  // ---------------------------------------------------------------- buildings or zones

  /** Shows what the visitor looks at, with the texts that belong to it (see style.css). */
  function updateView() {
    const { view } = settings;
    document.body.dataset.view = view;
    if (chosen && chosen.kind !== view) {
      chosen = null;
      outlineLayer.clearLayers();
    }
    show(buildingLayer, view === "buildings");
    show(zoneLayer, view === "zones");
  }

  map.on("zoomend", () => {
    colourBuildings();
    scaleDots();
  });
  map.on("moveend", placeNames); // also after zooming
  map.on("click", ({ latlng }) => {
    if (settings.view === "buildings") return choose(null);
    const column = Math.floor((latlng.lng - WEST) / size);
    const row = Math.floor((NORTH - latlng.lat) / size);
    const inside = column >= 0 && column < columns && row >= 0 && row < rows;
    const nr = inside ? cellAt[row * columns + column] : -1;
    choose(nr < 0 ? null : { kind: "zones", nr });
  });

  // ---------------------------------------------------------------- chosen place

  function choose(place) {
    chosen = place;
    outlineLayer.clearLayers();
    if (place) {
      const style = { ...thin, weight: 3 };
      const [x, y] = place.kind === "zones" ? cellCorner(place.nr) : [];
      const square = [
        [y, x],
        [y + size, x + size],
      ];
      outlineLayer.addLayer(place.kind === "zones" ? L.rectangle(square, style) : L.polygon(shapes[place.nr], style));
    }
    updateRoutes();
    if (place?.kind === "buildings") failed = shortfalls(settings); // the routes to this building are known now
    updatePlace();
    updateDistances();
    updateLegend();
    if (!place) return;
    // Keep the place next to the card. On a phone the card covers the panel, so bring the map to the top there, and close
    // the legend on it.
    if (narrow.matches) {
      find("map").scrollIntoView({ behavior: "smooth" });
      find("legend").parentElement.open = false;
    } else {
      const centre = outlineLayer.getLayers()[0].getBounds().getCenter();
      map.panInside(centre, { paddingTopLeft: [80, 80], paddingBottomRight: [find("place").offsetWidth + 60, 80] });
    }
  }

  /** A building or zone as a point that is connected to the streets. */
  function asPoint({ kind, nr }) {
    const { street, along, straight, lastPiece } = kind === "buildings" ? buildings : cells;
    const bits = lastPiece.get(nr) ?? [0n, 0n, 0n];
    const connection = { street: street[nr], along: along[nr], straight: straight[nr], bits };
    if (kind === "buildings") return { point: buildings.point[nr], ...connection };
    return { point: cellCorner(nr).map((v) => v + size / 2), ...connection };
  }

  /** Whether the alternative routes count too. For zones and for buildings far away that would take too long. */
  const isNear = (nr) => buildings.walk_m[nr] <= DATA.maximum.minutes * DATA.metresPerMinute;
  const allRoutesCount = () => chosen?.kind === "buildings" && isNear(chosen.nr);

  /** Finds and draws the shortest walk to the chosen place and the alternatives for it. While the day shelter is being
   *  dragged only the shortest one, to keep up with the mouse. */
  function updateRoutes() {
    routeLayer.clearLayers();
    routes = chosen ? network.routes(walks, asPoint(chosen), dragging ? { ...DATA.route, count: 1 } : DATA.route) : [];
    if (allRoutesCount() && !dragging) {
      buildings.along_routes[chosen.nr] = countBits(routes.reduce((all, { bits }) => all | bits, 0n));
    }
    for (const [i, { line }] of [...routes.entries()].reverse()) {
      const points = line.map(([x, y]) => [y, x]);
      const style = { ...thin, lineJoin: "round" };
      routeLayer.addLayer(L.polyline(points, { ...style, color: "#fff", weight: i ? 5 : 7, opacity: 0.8 }));
      routeLayer.addLayer(L.polyline(points, { ...style, weight: i ? 2.5 : 4, dashArray: i ? "6 5" : null }));
    }
  }

  /** The circles around the chosen place in which children, residents and green are counted. */
  const radii = () =>
    chosen && settings.distances ? [...new Set([settings.radius, START_RADIUS])].sort((a, b) => a - b) : [];

  function updatePlace() {
    circleLayer.clearLayers();
    const card = find("place");
    card.hidden = !chosen;
    if (!chosen) return;
    const { kind, nr } = chosen;
    const [x, y] = asPoint(chosen).point;
    for (const radius of radii()) {
      circleLayer.addLayer(L.circle([y, x], { ...thin, radius, weight: 1.5, dashArray: "1 4", lineCap: "round" }));
    }

    const isBuilding = kind === "buildings";
    const places = isBuilding ? buildings : cells;
    const count = CRITERIA.filter((_, bit) => failed[nr] & (1 << bit)).length;
    const makeRow = (name, value, verdict = "", className = verdict && (verdict === "voldoet" ? "pass" : "fail")) =>
      make(
        "tr",
        { className },
        make(
          "td",
          { className: "sign", title: verdict },
          make("span", { className: "screen-reader", textContent: verdict }),
        ),
        make("th", { scope: "row", textContent: name }),
        make("td", { textContent: value }),
      );
    const tableRows = CRITERIA.flatMap((criterion, bit) => {
      if (criterion.radius && criterion.radius !== settings.radius) return [];
      if (criterion.only && criterion.only !== kind) return [];
      const verdict = !isActive(criterion, settings) ? "" : failed[nr] & (1 << bit) ? "voldoet niet" : "voldoet";
      const value = criterion.value(places, nr);
      if (criterion.id !== "route" || routes.length < 2) return [makeRow(criterion.name, value, verdict)];
      // Every route on a row of its own. When only the shortest one counts, the first row is about that one.
      const all = allRoutesCount();
      const perRoute = routes.map(({ metres, bits }, i) => {
        const route = `${i ? "Andere" : "Kortste"} route (${number.format(Math.round(metres))} m)`;
        return makeRow(route, countBits(bits) || "geen", "", "detail");
      });
      const name = all ? "School of opvang langs de looproutes" : "School of opvang langs de kortste route";
      return [makeRow(name, value, verdict), ...perRoute.slice(all ? 0 : 1)];
    });
    const moveHere = make("button", { type: "button", className: "text-button", textContent: "Zet de dagopvang hier" });
    moveHere.addEventListener("click", () => change({ shelter: asPoint(chosen).point.map(Math.round) }));
    const close = make("button", { type: "button", className: "close", title: "Sluiten", textContent: "×" });
    close.setAttribute("aria-label", "Sluiten");
    close.addEventListener("click", () => choose(null));
    card.replaceChildren(
      close,
      make("h2", { textContent: isBuilding ? "Gebouw" : `Zone van ${size} bij ${size} meter` }),
      make("p", {
        className: "description",
        textContent: isBuilding ? describe(nr) : cells.mixed_use[nr] ? "Gemengd gebied" : "",
      }),
      make("p", {
        className: `verdict ${count ? "fail" : "pass"}`,
        textContent: count ? `Voldoet niet aan ${count} ${count === 1 ? "eis" : "eisen"}` : "Voldoet aan alle eisen",
      }),
      make("table", {}, make("tbody", {}, ...tableRows)),
      moveHere,
    );
  }

  /** Use and zoning of a building, for example "Kantoor en logies, bestemming gemengd". */
  function describe(nr) {
    const { use, use_names, zoning, zoning_names } = buildings;
    const names = use_names[use[nr]];
    const text = names.length > 1 ? `${names.slice(0, -1).join(", ")} en ${names.at(-1)}` : names[0];
    return `${text[0].toUpperCase()}${text.slice(1)}, bestemming ${zoning_names[zoning[nr]] || "onbekend"}`;
  }

  // ---------------------------------------------------------------- schools along the alternative routes

  // Finding the routes to one building takes some 15 milliseconds. So with the requirement on, the map starts with the
  // shortest routes and looks at the others in small steps, first for the buildings that meet all other requirements.
  let toCheck = [];
  let checking = 0;

  function planRouteChecks() {
    const { along_route, along_routes } = buildings;
    toCheck = [];
    if (settings.route && settings.view === "buildings" && !dragging) {
      // A building with a school along the shortest route fails anyway.
      toCheck = polygons.map((_, nr) => nr).filter((nr) => !along_route[nr] && along_routes[nr] < 0 && isNear(nr));
      const fails = failed.map((bits) => countBits(BigInt(bits)));
      toCheck.sort((a, b) => fails[b] - fails[a]); // the most important one last, because the last one is next
    }
    if (toCheck.length && !checking) checking = setTimeout(checkRoutes);
  }

  function checkRoutes() {
    checking = 0;
    const end = performance.now() + 30;
    let found = false;
    while (toCheck.length && performance.now() < end) {
      const nr = toCheck.pop();
      const bits = network.schoolsAlongRoutes(walks, asPoint({ kind: "buildings", nr }), DATA.route);
      buildings.along_routes[nr] = countBits(bits);
      found ||= bits > 0n;
    }
    if (found) {
      failed = shortfalls(settings);
      colourBuildings();
    }
    updatePanel();
    if (toCheck.length) checking = setTimeout(checkRoutes);
  }

  // ---------------------------------------------------------------- panel

  const EFFECT_TITLE = "Zoveel valt er alleen door deze eis af";
  const panelRows = []; // one function per row that shows the current settings
  let planned = 0;

  /** Change settings; the map follows in the next frame. */
  function change(changes) {
    Object.assign(settings, changes);
    if (!planned) planned = requestAnimationFrame(update);
  }

  function makeSwitch(criterion) {
    const check = make("input", { type: "checkbox", id: `criterion-${criterion.id}` });
    check.setAttribute("role", "switch");
    check.addEventListener("change", () => change({ [criterion.id]: check.checked }));
    const effect = make("span", { className: "effect", title: EFFECT_TITLE });
    const [button, info] = makeInfo(criterion);
    panelRows.push((effects) => {
      check.checked = settings[criterion.id];
      effect.textContent = effects.get(criterion.id);
    });
    const label = make("label", { htmlFor: check.id, textContent: criterion.title });
    const { required, note, noteForZones } = criterion;
    const notes = [make("span", { textContent: note })];
    if (noteForZones) {
      notes[0].className = "for-buildings";
      notes.push(make("span", { className: "for-zones", textContent: noteForZones }));
    }
    const footnote = required ? [make("span", { textContent: `Gemeente: ${required}` })] : notes;
    const row = make(
      "div",
      { className: "criterion switch" },
      make("span", { className: "title" }, label, button),
      check,
      info,
      make("p", { className: "footnote" }, ...footnote, effect),
    );
    if (required) row.append(make("p", { className: "footnote" }, ...notes));
    return row;
  }

  /** A slider. With several requirements (circles of different sizes) it works on the chosen one. */
  function makeSlider(criteria) {
    const [first] = criteria;
    const current = () => criteria.find((c) => !c.radius || c.radius === settings.radius);
    const id = `criterion-${first.id}`;
    const slider = make("input", { type: "range", id, min: 0, step: 1 });
    const value = make("output", { htmlFor: id });
    const track = make("div", { className: `slider allowed-${first.allowed}` }, slider);
    const required = make("span");
    const effect = make("span", { className: "effect", title: EFFECT_TITLE });
    if (first.required) {
      const mark = make("i", { className: "mark" });
      mark.style.setProperty("--p", first.steps.indexOf(first.start) / (first.steps.length - 1));
      track.append(mark);
      required.textContent = `Gemeente: ${first.required}`;
    }
    slider.addEventListener("input", () => change({ [current().id]: current().steps[slider.value] }));

    const [button, info] = makeInfo(first);
    const title = make(
      "span",
      { className: "title" },
      make("label", { htmlFor: id, textContent: first.title }),
      button,
    );
    const row = make("div", { className: "criterion" }, make("div", { className: "heading" }, title, value), info);
    if (first.only) row.classList.add(`for-${first.only}`);
    const radiusButtons = [];
    if (criteria.length > 1) {
      const choice = make("div", { className: "choice small" });
      choice.setAttribute("role", "radiogroup");
      choice.setAttribute("aria-label", "Straal van de cirkel");
      for (const { radius } of criteria) {
        const radio = make("input", { type: "radio", name: "radius", value: radius });
        radio.addEventListener("change", () => change({ radius }));
        radiusButtons.push(radio);
        choice.append(make("label", {}, radio, make("span", { textContent: `${radius} m` })));
      }
      row.append(make("div", { className: "radii" }, "binnen", choice));
    }
    row.append(track, make("p", { className: "footnote" }, required, effect));

    panelRows.push((effects) => {
      const criterion = current();
      const position = criterion.steps.indexOf(settings[criterion.id]);
      const active = isActive(criterion, settings);
      slider.max = criterion.steps.length - 1;
      slider.value = position;
      track.style.setProperty("--p", position / (criterion.steps.length - 1));
      row.classList.toggle("off", !active);
      value.textContent = active ? criterion.text(settings[criterion.id]) : "geen grens";
      slider.setAttribute("aria-valuetext", value.textContent);
      effect.textContent = effects.get(criterion.id) ?? "";
      for (const radio of radiusButtons) radio.checked = Number(radio.value) === settings.radius;
    });
    return row;
  }

  /** The i next to the number, one for the buildings and one for the zones. The explanation is below the block with the
   *  number, which stays in view while the panel scrolls, so after scrolling the panel goes back to it. */
  function addPlacesInfo(view) {
    const box = find(`info-${view}`);
    const button = makeInfoButton(box, box.querySelector("h2").textContent);
    button.classList.add(`for-${view}`);
    button.addEventListener("click", () => {
      if (box.hidden) return;
      const covered = box.getBoundingClientRect().top - find("result").getBoundingClientRect().bottom;
      if (covered < 0) (narrow.matches ? window : find("panel")).scrollBy(0, covered);
    });
    find("count-line").append(button);
  }

  function buildPanel() {
    for (const group of GROUPS) {
      const block = make("fieldset", {}, make("legend", { textContent: group.title }));
      if (group.note) block.append(make("p", { className: "note", textContent: group.note }));
      const criteria = CRITERIA.filter((c) => c.group === group.id);
      const circles = criteria.filter((c) => c.radius);
      if (circles.length) block.append(makeSlider(circles));
      for (const criterion of criteria.filter((c) => !c.radius)) {
        block.append(criterion.type === "switch" ? makeSwitch(criterion) : makeSlider([criterion]));
        if (criterion.id === "walk") block.append(find("shelter-note"));
      }
      find("criteria").append(block);
    }
  }

  /** The surface of a number of zones, and its unit. */
  const surface = (n) => {
    const m2 = n * size ** 2;
    return m2 < 1e5 ? [number.format(m2), "m²"] : [number.format(m2 / 1e6), "km²"];
  };
  // How the panel says how many buildings or zones meet everything, and how many a requirement costs
  const WORDING = {
    buildings: {
      result: (n) => [n ? number.format(n) : "Geen", n > 1 ? "gebouwen voldoen" : "gebouw voldoet"],
      cost: (n) => `${n ? number.format(n) : "geen"} ${n === 1 ? "gebouw" : "gebouwen"}`,
    },
    zones: {
      result: (n) => (n ? [surface(n)[0], `${surface(n)[1]} voldoet`] : ["Geen", "plek voldoet"]),
      cost: (n) => (n ? surface(n).join(" ") : "geen plekken"),
    },
  };

  function updatePanel() {
    const { result, cost } = WORDING[settings.view];
    const counts = new Uint32Array(1 << CRITERIA.length); // how many fail exactly these requirements
    for (let i = 0; i < failed.length; i++) counts[failed[i]]++;
    [find("count").textContent, find("count-text").textContent] = result(counts[0]);
    // The buildings that meet all other requirements are checked first. Until then the number can still go down.
    find("count-live").setAttribute("aria-busy", toCheck.length > 0 && !failed[toCheck.at(-1)]);
    const { view, distances, light } = startSettings();
    find("reset").disabled = !toText({ ...settings, view, distances, light, candidates: [] });
    for (const radio of document.querySelectorAll('input[name="view"]')) radio.checked = radio.value === settings.view;

    const effects = new Map(
      CRITERIA.map((criterion, bit) => [
        criterion.id,
        isActive(criterion, settings) ? `Kost ${cost(counts[1 << bit])}` : "",
      ]),
    );
    if (toCheck.length) effects.set("route", `Nog ${toCheck.length} nakijken`);
    for (const showRow of panelRows) showRow(effects);
  }

  function updateLegend() {
    const item = (className, text, style = {}) => {
      const sign = make("i", { className });
      for (const [name, value] of Object.entries(style)) sign.style.setProperty(`--${name}`, value);
      return make("li", {}, sign, text);
    };
    const tinted = ([colour, edge]) => ({ colour, edge });
    const isOn = (id) =>
      isActive(
        CRITERIA.find((c) => c.id === id),
        settings,
      );
    const { distances, view } = settings;
    const items = [item("area", "Voldoet", { colour: view === "zones" ? "rgb(37 125 224 / 0.7)" : COLOUR.pass })];
    if (view === "buildings") items.push(item("area", "Voldoet niet", { colour: COLOUR.fail }));
    if (distances && settings.walk) items.push(item("line limit", `${settings.walk} min lopen van de dagopvang`));
    if (distances && homeDistance()) {
      const except = settings.home === MUNICIPALITY ? ", behalve in gemengd gebied" : "";
      items.push(item("tint", `Tot ${homeDistance()} m van een woning${except}`, tinted(TINT.home)));
    }
    for (const { name, colour, tint, layer, distance, criteria } of childPlaces) {
      const visible = criteria.some(isOn);
      show(layer, visible);
      if (!visible) continue;
      if (distances && isOn(distance)) {
        items.push(item("tint dot", `Tot ${settings[distance]} m van ${name}`, { dot: colour, ...tinted(tint) }));
      } else
        items.push(
          item(
            "dot",
            name.replace(/^een (.)/, (_, letter) => letter.toUpperCase()),
            { dot: colour },
          ),
        );
    }
    if (routes.length) items.push(item("line", "Kortste looproute"));
    if (routes.length > 1)
      items.push(item("line dashed", routes.length > 2 ? "Andere looproutes" : "Andere looproute"));
    if (routes.length && distances && settings.route) {
      const text = countingRoutes().length > 1 ? "de looproutes" : "de kortste looproute";
      items.push(item("tint", `Tot ${DATA.route.buffer} m van ${text}`, tinted(TINT.school)));
    }
    if (radii().length) {
      items.push(item("circle", `${radii().length > 1 ? "Cirkels" : "Cirkel"} van ${radii().join(" en ")} m`));
    }
    if (settings.light) {
      const style = { dot: COLOUR.light, colour: COLOUR.light, edge: "transparent" };
      items.push(item("tint dot light", `Tot ${DATA.lightRange} m van een lichtmast`, style));
    }
    find("legend").replaceChildren(...items);
  }

  // ---------------------------------------------------------------- everything together

  let saving;
  function update() {
    planned = 0;
    updateView();
    updateWalks();
    updateRoutes();
    failed = shortfalls(settings);
    if (settings.view === "zones") drawZones();
    colourBuildings();
    planRouteChecks();
    updatePanel();
    updateShelter();
    updateLayers();
    updatePlace();
    updateDistances();
    updateLegend();
    // Browsers allow only so many changes of the address in a short time.
    clearTimeout(saving);
    saving = setTimeout(() => {
      const text = toText(settings);
      if (text !== location.hash.slice(1)) history.replaceState(null, "", `#${text}`);
    }, 300);
  }

  buildPanel();
  addPlacesInfo("buildings");
  addPlacesInfo("zones");
  find("buildings-counted").textContent = number.format(buildings.shape.length);
  find("buildings-existing").textContent = number.format(DATA.existingBuildings);
  find("fetched").textContent = fetched;
  find("reset").addEventListener("click", () => {
    const { view, distances, light, candidates: shown } = settings; // only the requirements and the day shelter change
    change({ ...startSettings(), view, distances, light, candidates: shown });
  });
  find("shelter-reset").addEventListener("click", () => change({ shelter: null }));
  window.addEventListener("hashchange", () => change(fromText(location.hash.slice(1))));
  window.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    choose(null);
    openList(false);
  });
  document.fonts.ready.then(placeNames); // the names are wider or narrower in another font
  for (const radio of document.querySelectorAll('input[name="view"]')) {
    radio.addEventListener("change", () => change({ view: radio.value }));
  }
  for (const radio of document.querySelectorAll('input[name="background"]')) {
    radio.addEventListener("change", () => {
      for (const [name, layer] of Object.entries(tiles)) show(layer, name === radio.value);
    });
  }
  if (location.protocol.startsWith("http")) {
    const button = find("share");
    button.hidden = false;
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(location.href);
      } catch {
        return prompt("Kopieer deze link:", location.href);
      }
      const text = button.textContent;
      button.textContent = "Link gekopieerd";
      setTimeout(() => (button.textContent = text), 2000);
    });
  }

  // Start with the area within the walking time of the municipality.
  const reach = DATA.required.minutes * DATA.metresPerMinute * 0.8;
  const [x, y] = settings.shelter ?? DATA.dayShelter;
  map.fitBounds([
    [y - reach, x - reach],
    [y + reach, x + reach],
  ]);
  update();
})();
