// The requirements and the layers: which values every slider has, when a place meets a requirement, and which data is
// behind it. The walking distances come from walking.js, all other values were computed beforehand (data.js).
"use strict";

const DATA = window.MAP_DATA;
const number = new Intl.NumberFormat("nl-NL", { maximumFractionDigits: 1 });
const range = (from, to, step) => Array.from({ length: (to - from) / step + 1 }, (_, i) => from + i * step);

// Slider positions: a number, null (no limit) or "municipality" (its rule for the distance to homes).
const NONE = null;
const MUNICIPALITY = "municipality";
const CHILD_PLACE_DISTANCES = [NONE, 25, 50, 75, 100, 150, 200, 250, 300, 400, DATA.maximum.childPlace];

const metres = (m, maximum) => (m > maximum ? `meer dan ${maximum} m` : `${number.format(m)} m`);
const fromTo = (low, high) => (low === high ? number.format(low) : `${number.format(low)} tot ${number.format(high)}`);

// Where the data comes from, as the visitor reads it behind the info buttons
const [fetched, osmDate] = [DATA.dates.fetched, DATA.dates.osm].map((date) =>
  new Date(date).toLocaleDateString("nl-NL", { dateStyle: "long" }),
);
const SOURCES = {
  streets: `Straten en paden: OpenStreetMap, ${osmDate}`,
  homes: `Woningen: BAG van het Kadaster, ${fetched}`,
  buildings: `Gebouwen: BAG van het Kadaster, ${fetched}`,
  zoning: `Bestemming: ruimtelijke plannen op PDOK, ${fetched}`,
  ground: `Straat, water en gebouwen: BGT, ${fetched}`,
  cbs: "Aantallen: CBS, cijfers per vierkant, 2025",
  schools: "Scholen: DUO en OpenStreetMap, december 2026",
  childCare: "Kinderopvang: Landelijk Register Kinderopvang, december 2026",
  playPlaces: `Speelplekken: OpenStreetMap, ${osmDate}, en één veldje uit de BGT`,
  green: `Groen: BGT, ${fetched}`,
  nature: `Natura 2000: RVO, ${fetched}`,
  lightPoles: `Lichtmasten: BGT, ${fetched}`,
  candidates: "Lijst: gemeente Ede, 12 december 2025",
};
const CBS_INFO =
  "Het CBS telt per vierkant van 100 meter. Een vierkant telt mee voor het deel dat binnen de cirkel valt. Kleine " +
  "aantallen maakt het CBS niet bekend. Daarom staat er bij een gekozen plek soms “40 tot 52”. De kaart vergelijkt met " +
  "het laagste getal.";
// The article behind the alternative routes, cited as is usual in English
const SHORTEST_PATHS = {
  authors: "Chondrogiannis, T., Bouros, P., Gamper, J., Leser, U., & Blumenthal, D. B. (2020). ",
  title: "Finding k-shortest paths with limited overlap. ",
  journal: "The VLDB Journal, 29",
  pages: "(5), 1023–1047. ",
  doi: "https://doi.org/10.1007/s00778-020-00604-x",
};
const FROM_WHERE = "Hemelsbreed, vanaf het adres van het gebouw of het midden van de zone.";

/** A limit on the number of children within a circle around the place. */
const childrenWithin = (radius, steps) => ({
  id: `children${radius}m`,
  radius,
  group: "children",
  title: "Kinderen tot 15 jaar",
  allowed: "right",
  steps: [NONE, ...steps],
  start: NONE,
  text: (limit) => `hooguit ${number.format(limit)}`,
  // Suppressed CBS values count as 0 here, so a place only fails when the number is above the limit for certain.
  meets: (p, i, limit) => p[`children_${radius}m`][i] <= limit,
  name: `Kinderen binnen ${radius} m`,
  value: (p, i) => fromTo(p[`children_${radius}m`][i], p[`children_${radius}m_max`][i]),
  info: [CBS_INFO],
  sources: [SOURCES.cbs],
});

/** The schools and nurseries that count for a place: along all routes as far as those are known, otherwise along the
 *  shortest one. */
const schoolsPassed = (p, i) => (p.along_routes?.[i] >= 0 ? p.along_routes[i] : p.along_route[i]);

// Per requirement: `meets` tells whether place i meets the limit, `text` is the limit in words, and `name` and `value`
// describe the place itself. `info`, `sources` and `method` are behind the info button. The `steps` of a slider go from
// left to right, and `allowed` is the side of the handle that meets the limit, which is blue. A slider without a value
// from the municipality starts on the left without a limit, and gets stricter to the right. With `only` a requirement is
// for buildings or for zones, and otherwise for both.
const { route: ROUTE } = DATA;
const CRITERIA = [
  {
    id: "walk",
    group: "municipality",
    title: "Lopen naar de dagopvang",
    allowed: "left",
    steps: [...range(5, DATA.maximum.minutes, 1), NONE],
    start: DATA.required.minutes,
    required: `${DATA.required.minutes} min`,
    text: (limit) => `hooguit ${limit} min (${number.format((limit * DATA.metresPerMinute) / 1000)} km)`,
    meets: (p, i, limit) => p.walk_m[i] <= limit * DATA.metresPerMinute,
    name: "Lopen naar de dagopvang",
    value: (p, i) => `${Math.round(p.walk_m[i] / DATA.metresPerMinute)} min (${number.format(p.walk_m[i])} m)`,
    info: [
      "De kortste route over straten en paden, met 5 km per uur. De dagopvang staat nu aan De Halte. Als je hem " +
        "versleept, rekent de kaart alle routes opnieuw uit.",
    ],
    sources: [SOURCES.streets],
  },
  {
    id: "home",
    group: "municipality",
    title: "Afstand tot woningen",
    allowed: "right",
    steps: [NONE, MUNICIPALITY, 10, 15, 20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 175, 200, DATA.maximum.home],
    start: MUNICIPALITY,
    required: `${DATA.required.home} m, gemengd 0 m`,
    text: (limit) =>
      limit === MUNICIPALITY ? `${DATA.required.home} m, gemengd gebied 0 m` : `overal minstens ${limit} m`,
    meets: (p, i, limit) =>
      limit === MUNICIPALITY ? p.mixed_use[i] === 1 || p.home_m[i] >= DATA.required.home : p.home_m[i] >= limit,
    name: "Dichtstbijzijnde woning",
    value: (p, i) => {
      if (p.dwellings_inside?.[i]) return "in het gebouw zelf";
      return !p.dwellings_inside && p.home_m[i] === 0 ? "in deze zone" : metres(p.home_m[i], DATA.maximum.home);
    },
    info: [
      "Van gevel tot gevel. Bij een zone telt de rand van het vak. Een woning is een pand met minstens één adres met een " +
        "woonfunctie. Gemengd gebied is een plek met de bestemming Centrum of Gemengd.",
    ],
    sources: [SOURCES.homes, SOURCES.zoning],
  },
  {
    id: "floor",
    group: "municipality",
    title: "Vloeroppervlak",
    allowed: "right",
    steps: [300, 350, 400, DATA.required.floorArea, 500, 600, 700, 800, 1000, 1250, 1500, 2000, 2500, 3000],
    start: DATA.required.floorArea,
    required: `${DATA.required.floorArea} m²`,
    only: "buildings",
    text: (limit) => `minstens ${number.format(limit)} m²`,
    meets: (p, i, limit) => p.floor_area_m2[i] >= limit,
    name: "Vloeroppervlak",
    value: (p, i) => `${number.format(p.floor_area_m2[i])} m²`,
    info: [
      "Het grootste adres in het gebouw, adressen worden niet opgeteld. De gemeente rekent met bruto oppervlak, dat valt " +
        "iets hoger uit.",
    ],
    sources: [SOURCES.buildings],
  },
  {
    id: "ground",
    group: "municipality",
    title: "Grond zonder straat of gebouw",
    allowed: "right",
    steps: [300, 350, 400, DATA.required.floorArea, 500, 550, 600, DATA.cells.size ** 2],
    start: DATA.required.floorArea,
    required: `${DATA.required.floorArea} m² vloer`,
    only: "zones",
    text: (limit) => `minstens ${limit} m²`,
    meets: (p, i, limit) => p.free_m2[i] >= limit,
    name: "Grond zonder straat of gebouw",
    value: (p, i) => `${p.free_m2[i]} m²`,
    info: [
      `De gemeente vraagt ${DATA.required.floorArea} m² vloer. Voor één bouwlaag is dan ook ${DATA.required.floorArea} m² ` +
        `grond nodig. Een hele zone is ${DATA.cells.size ** 2} m².`,
      "Bij de straat horen ook stoepen, fietspaden, parkeerplaatsen, bermen en spoor. Water telt niet als grond. Tuinen, " +
        "weilanden en bos wel.",
    ],
    sources: [SOURCES.ground],
  },
  {
    id: "route",
    group: "municipality",
    title: "Geen school of kinderopvang langs de looproutes",
    required: "niet wenselijk",
    note: `Drie routes, ${ROUTE.buffer} m aan weerszijden, theta ${number.format(ROUTE.theta)}`,
    noteForZones: `Alleen de kortste route, ${ROUTE.buffer} m aan weerszijden`,
    type: "switch",
    start: true,
    meets: (p, i) => schoolsPassed(p, i) === 0,
    name: "School of opvang langs de looproute",
    value: (p, i) => (schoolsPassed(p, i) ? number.format(schoolsPassed(p, i)) : "geen"),
    info: [
      "De gemeente noemt een looproute langs een school of kinderopvang niet wenselijk, maar geeft geen afstand. De " +
        `${ROUTE.buffer} m is een eigen keuze.`,
      `De kaart kijkt naar de kortste route naar de dagopvang en naar hooguit ${ROUTE.count - 1} andere. Een andere route ` +
        `is hooguit ${Math.round((ROUTE.detour - 1) * 100)}% langer.`,
      "Theta bepaalt welk deel van een eerdere route een andere route mag delen, van 0 (niets) tot 1 (alles). De kaart " +
        `gebruikt ${number.format(ROUTE.theta)}, dus hooguit de helft. Een straat binnen ${ROUTE.overlapDistance} m van ` +
        "een eerdere route telt als gedeeld.",
      `Bij zones en bij gebouwen verder dan ${DATA.maximum.minutes} minuten lopen telt alleen de kortste route.`,
    ],
    sources: [SOURCES.streets, SOURCES.schools, SOURCES.childCare],
    method: SHORTEST_PATHS,
  },
  childrenWithin(100, [100, 80, 60, 50, 40, 30, 25, 20, 15, 10, 5, 0]),
  childrenWithin(250, [500, 400, 300, 250, 200, 150, 125, 100, 75, 50, 40, 30, 20, 10, 0]),
  {
    id: "school",
    group: "children",
    title: "Afstand tot school of kinderopvang",
    allowed: "right",
    steps: CHILD_PLACE_DISTANCES,
    start: NONE,
    text: (limit) => `minstens ${limit} m`,
    meets: (p, i, limit) => p.school_childcare_m[i] >= limit,
    name: "School of kinderopvang",
    value: (p, i) => metres(p.school_childcare_m[i], DATA.maximum.childPlace),
    info: [`${FROM_WHERE} Kinderopvang is een kinderdagverblijf of buitenschoolse opvang.`],
    sources: [SOURCES.schools, SOURCES.childCare],
  },
  {
    id: "play",
    group: "children",
    title: "Afstand tot speelplek",
    allowed: "right",
    steps: CHILD_PLACE_DISTANCES,
    start: NONE,
    text: (limit) => `minstens ${limit} m`,
    meets: (p, i, limit) => p.play_place_m[i] >= limit,
    name: "Speelplek",
    value: (p, i) => metres(p.play_place_m[i], DATA.maximum.childPlace),
    info: [
      `${FROM_WHERE} Open veldjes om te voetballen, basketballen of skaten tellen mee tot ` +
        `${number.format(DATA.maximum.playField)} m². Grotere velden zijn van een sportclub.`,
    ],
    sources: [SOURCES.playPlaces],
  },
  {
    id: "residents",
    group: "surroundings",
    title: "Inwoners binnen 250 m",
    allowed: "right",
    steps: [NONE, 1750, 1500, 1250, 1000, 800, 700, 600, 500, 400, 300, 200, 150, 100, 50, 0],
    start: NONE,
    text: (limit) => `hooguit ${number.format(limit)}`,
    meets: (p, i, limit) => p.residents_250m[i] <= limit,
    name: "Inwoners binnen 250 m",
    value: (p, i) => fromTo(p.residents_250m[i], p.residents_250m_max[i]),
    info: [CBS_INFO],
    sources: [SOURCES.cbs],
  },
  {
    id: "green",
    group: "surroundings",
    title: "Struiken en bos binnen 250 m",
    allowed: "right",
    steps: [NONE, 15, 12, 10, 8, 6, 5, 4, 3, 2, 1, 0],
    start: NONE,
    text: (limit) => `hooguit ${limit} hectare`,
    meets: (p, i, limit) => p.green_ha[i] <= limit,
    name: "Struiken en bos",
    value: (p, i) => `${number.format(p.green_ha[i])} hectare`,
    info: ["Groen waar je niet goed doorheen kijkt: struiken, houtwallen en bos, binnen een cirkel van 250 meter."],
    sources: [SOURCES.green],
  },
  {
    id: "nature",
    group: "surroundings",
    title: "Niet in natuurgebied",
    note: "Dit is geen eis van de gemeente.",
    type: "switch",
    start: true,
    meets: (p, i) => p.nature[i] === 0,
    name: "Natuurgebied",
    value: (p, i) => (p.nature[i] ? "ja" : "nee"),
    info: ["Natuurgebied is hier een beschermd gebied van Natura 2000, zoals de Veluwe."],
    sources: [SOURCES.nature],
  },
];
const START_RADIUS = 250;

/** The visitor looks at existing buildings, or at zones: every other place in the municipality. */
const placesOf = ({ view }) => (view === "zones" ? DATA.cells : DATA.buildings);

// Layers that can be switched on and off. They do not change which places meet the requirements.
const LAYERS = [
  {
    id: "distances",
    title: "Afstanden",
    start: true,
    info: [
      "Laat de afstanden van de schuifjes zien. Binnen de donkere lijn loop je op tijd naar de dagopvang. Een plek in een " +
        "gekleurd vlak ligt te dicht bij een woning, school, kinderopvang of speelplek.",
      "Kies je een plek, dan zie je ook de cirkels waarin de inwoners en kinderen geteld zijn.",
    ],
  },
  {
    id: "light",
    title: "Lichtmasten",
    start: false,
    info: [
      `Lichtmasten langs straten en paden, met een cirkel van ${DATA.lightRange} m eromheen. De BGT is niet compleet. ` +
        "Waar geen lichtmast staat, kan er dus toch een zijn.",
    ],
    sources: [SOURCES.lightPoles],
  },
  {
    id: "candidates",
    title: "Kandidaatlocaties",
    info: [
      `De ${DATA.candidates.length} locaties op de longlist van de gemeente. Deze laag laat alleen zien waar ze liggen. ` +
        "Past een naam niet op de kaart, zoom dan in of wijs de naam aan in de lijst.",
    ],
    sources: [SOURCES.candidates],
  },
];

/** The settings at the start: existing buildings, the requirements of the municipality, the day shelter where it is now
 *  (null), and none of the candidate locations on the map. */
function startSettings() {
  const criteria = Object.fromEntries(CRITERIA.map((c) => [c.id, c.start]));
  const [distances, light] = LAYERS.map((layer) => layer.start);
  return { view: "buildings", shelter: null, distances, light, candidates: [], radius: START_RADIUS, ...criteria };
}

/** Whether a requirement takes part. Of the circles for children only the chosen one does. */
function isActive(criterion, settings) {
  if (criterion.only && criterion.only !== settings.view) return false;
  if (criterion.type === "switch") return settings[criterion.id];
  return settings[criterion.id] !== NONE && (!criterion.radius || criterion.radius === settings.radius);
}

/** For every building or zone the requirements it fails, as bits in the order of CRITERIA. 0 means that it meets all of
 *  them. */
function shortfalls(settings) {
  const places = placesOf(settings);
  const result = new Uint16Array(places.walk_m.length);
  CRITERIA.forEach((criterion, nr) => {
    if (!isActive(criterion, settings)) return;
    const limit = settings[criterion.id];
    for (let i = 0; i < result.length; i++) if (!criterion.meets(places, i, limit)) result[i] |= 1 << nr;
  });
  return result;
}

/**
 * The settings that differ from the start as a text for the address bar, for example "zones-walk25-home50". A day shelter
 * that was moved is written with its coordinates, for example "shelter174900x449700", and candidate locations on the map
 * with their numbers, for example "candidates3x7", or "candidatesall".
 */
function toText(settings) {
  const start = startSettings();
  const write = (id, value) => id + (value === NONE ? "none" : value === true ? "on" : value === false ? "off" : value);
  const parts = [
    ...CRITERIA.filter((c) => !c.radius || c.radius === settings.radius).map((c) => c.id),
    "distances",
    "light",
  ]
    .filter((id) => settings[id] !== start[id])
    .map((id) => write(id, settings[id]));
  if (settings.view !== start.view) parts.unshift(settings.view);
  if (settings.shelter) parts.push(`shelter${settings.shelter.join("x")}`);
  const numbers = [...settings.candidates].sort((a, b) => a - b);
  if (numbers.length) parts.push(`candidates${numbers.length < DATA.candidates.length ? numbers.join("x") : "all"}`);
  return parts.join("-");
}

const WORDS = new Map([
  ["none", NONE],
  ["on", true],
  ["off", false],
]);

function fromText(text) {
  const settings = startSettings();
  for (const part of text.split("-")) {
    if (part === "zones") settings.view = part;
    const shelter = /^shelter(\d{6})x(\d{6})$/.exec(part);
    if (shelter) settings.shelter = shelter.slice(1).map(Number);
    const candidates = /^candidates(all|[\dx]+)$/.exec(part)?.[1];
    if (candidates) {
      const chosen = ({ nr }) => candidates === "all" || candidates.split("x").includes(String(nr));
      settings.candidates = DATA.candidates.filter(chosen).map(({ nr }) => nr);
    }
    const layer = /^(distances|light)(on|off)$/.exec(part);
    if (layer) settings[layer[1]] = WORDS.get(layer[2]);
    const criterion = CRITERIA.find((c) => part.startsWith(c.id));
    if (!criterion) continue;
    const rest = part.slice(criterion.id.length);
    const value = WORDS.has(rest) ? WORDS.get(rest) : rest === MUNICIPALITY ? rest : Number(rest);
    const valid = criterion.type === "switch" ? typeof value === "boolean" : criterion.steps.includes(value);
    if (!valid) continue;
    settings[criterion.id] = value;
    if (criterion.radius) settings.radius = criterion.radius;
  }
  return settings;
}
