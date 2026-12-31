// SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
//
// SPDX-License-Identifier: Apache-2.0

// Runs the scripts of the web map without a browser, for test_browser.py. Usage:
//   node browser.js <folder web> <file with the questions> > answers.json
"use strict";

const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { runInThisContext } = require("node:vm");

const [web, questions] = process.argv.slice(2);
globalThis.window = globalThis;
globalThis.L = { Canvas: { extend: () => null } }; // the part of areas.js that needs a map is not tested here
globalThis.Path2D = class {
  lines = [];
  moveTo(x, y) {
    this.lines.push([[x, y]]);
  }
  lineTo(x, y) {
    this.lines.at(-1).push([x, y]);
  }
  closePath() {}
};
for (const name of ["data", "unpack", "walking", "criteria", "areas"]) {
  runInThisContext(readFileSync(join(web, `${name}.js`), "utf8"), `${name}.js`);
}

globalThis.answer = runInThisContext(`(async ({ starts, routesTo, columns, texts, view, distances, contours }) => {
  await unpack(DATA);
  const { buildings, cells } = DATA;
  const network = new WalkingNetwork(DATA.streets, DATA.corner, DATA.schools, DATA.route.buffer);
  const sum = (array) => array.reduce((a, b) => a + b, 0);
  const walk = ({ walk_m, along_route }) => ({ walk_m: Array.from(walk_m), along_route: Array.from(along_route) });
  const place = (nr) => ({
    point: buildings.point[nr],
    street: buildings.street[nr],
    along: buildings.along[nr],
    straight: buildings.straight[nr],
    bits: buildings.lastPiece.get(nr) ?? [0n, 0n, 0n],
  });
  const walksFrom = ([x, y]) => {
    const walks = network.walksFrom(x, y);
    for (const places of [buildings, cells]) network.measure(walks, places);
    return walks;
  };

  const perStart = starts.map((start) => {
    const walks = walksFrom(start);
    const routes = routesTo.map((nr) => network.routes(walks, place(nr), DATA.route));
    return {
      buildings: walk(buildings),
      cells: { ...walk(cells), values: Object.fromEntries(columns.map((k) => [k, sum(cells[k])])) },
      routes: routes.map((r) => r.map(({ metres, line, bits }) => ({ metres, line, along: countBits(bits) }))),
      alongAny: routes.map((r) => countBits(r.reduce((all, { bits }) => all | bits, 0n))),
      alongAnyQuick: routesTo.map((nr) => countBits(network.schoolsAlongRoutes(walks, place(nr), DATA.route))),
    };
  });

  walksFrom(DATA.dayShelter);
  const settings = texts.map((text) => {
    const read = fromText(text);
    return { text: toText(read), count: shortfalls(read).filter((bits) => !bits).length };
  });

  const homes = Outlines.fromSteps(DATA.homes, DATA.outlineStep);
  const drawn = distances.map((distance) => {
    const paths = new Set();
    const pen = { stroke: (path) => paths.add(path), fill: (path) => paths.add(path) };
    homes.draw(pen, view, distance);
    return { width: pen.lineWidth, lines: [...paths].flatMap(({ lines }) => lines) };
  });

  const lines = contours.map(({ values, columns, limit }) =>
    contour(Float32Array.from(values, (v) => v ?? Infinity), columns, limit));
  return { perStart, settings, drawn, contours: lines };
})`);

answer(JSON.parse(readFileSync(questions, "utf8"))).then((result) => process.stdout.write(JSON.stringify(result)));
