# Search map for a night shelter in Ede: the calculation

Python computes everything that does not change: distances, counts, and the street that every place is connected to. The
web map in `../kaart` computes the walks, so that the day shelter can be moved, and compares everything with the sliders.
How things are measured is explained in Dutch in [`../METHODE.md`](../METHODE.md).

    uv sync
    uv run python main.py                    compute and fill the map, with the files in inputs/
    uv run python main.py --export FOLDER    also write the map as a single file, and all values for QGIS
    uv run pytest

To fetch all input again, `prepare` needs two files besides PDOK: the extract of Gelderland from
[Geofabrik](https://download.geofabrik.de/europe/netherlands.html) (`.osm.pbf`), and the squares of 100 m from
[CBS](https://www.cbs.nl/nl-nl/dossier/nederland-regionaal/geografische-data/kaart-van-100-meter-bij-100-meter-met-statistieken)
(`.gpkg`). The candidate locations, and the schools and child care in the town of Ede, are the points of the report. They
stay as they are.

    uv run python main.py prepare gelderland.osm.pbf cbs_vk100_2025.gpkg

| File | Contents |
|---|---|
| `settings.py` | All choices: area, requirements, distances, sources |
| `webmap/inputs.py` | Collects, stores and reads all input: one file per layer in `inputs/`, most of them FlatGeobuf |
| `webmap/pdok.py` | BAG, BGT, zoning plans, Natura 2000, municipal border and addresses from PDOK |
| `webmap/child_places.py` | Schools, child care and play places |
| `webmap/network.py` | The walking network, and the walk from one point to all places at once |
| `webmap/places.py` | Which buildings and grid cells take part |
| `webmap/measures.py` | The values behind the other sliders |
| `webmap/outputs.py` | `data.js`, the map as a single file, and the files for QGIS |
| `../kaart/unpack.js` | Unpacks the arrays in `data.js` |
| `../kaart/walking.js` | The walks as in `network.py`, and the routes to one place (k shortest paths with limited overlap) |
| `../kaart/criteria.js` | The requirements, the steps of the sliders, the comparison, and the texts behind the info buttons |
| `../kaart/areas.js` | Draws the distances and the line around the walking time |
| `../kaart/map.js` | The map and the panel |

## Which file belongs to which slider

| On the map | Python in `webmap/` |
|---|---|
| Which buildings take part | `places.py`: `takes_part` for the addresses and `candidate_buildings` for the buildings. How many are left after every step is under `selection` in `inputs/sources.json` |
| Andere plekken | `places.py`: `grid_cells`. In the code these zones are called cells |
| Lopen naar de dagopvang | `network.py`. The distance itself is computed by `../kaart/walking.js` |
| Afstand tot woningen | `places.py` (buildings with homes) and `measures.py` (distance), for the mixed-use area `pdok.py` and `measures.py` |
| Vloeroppervlak | `places.py` |
| Grond zonder straat of gebouw | `inputs.py` (BGT) and `measures.py`: `free_ground`. Only for the zones |
| Geen school of kinderopvang langs de looproutes | `child_places.py` and `network.py`. The routes are computed by `../kaart/walking.js` |
| Kinderen tot 15 jaar, inwoners | `inputs.py` (CBS squares) and `measures.py` |
| Afstand tot school of kinderopvang | `child_places.py` and `measures.py` |
| Afstand tot speelplek | `child_places.py` (OpenStreetMap, and the football field from the BGT) and `measures.py` |
| Struiken en bos | `inputs.py` (BGT) and `measures.py` |
| Niet in natuurgebied | `pdok.py` (Natura 2000) and `measures.py` |
| Layer Afstanden | `outputs.py` (outlines), drawn by `../kaart/areas.js` |
| Layer Lichtmasten | `inputs.py` (BGT) and `outputs.py`, drawn by `../kaart/areas.js` |
| Layer Kandidaatlocaties | `inputs/candidate_locations.fgb`, the points of the report. It is no requirement |

Limits, radii and the buildings that take part are in `settings.py`. The steps of the sliders and the comparison itself are
in `../kaart/criteria.js`.

## Drawing distances

The map does not store buffers. It draws a line of twice the distance around every home, school or play place, so the same
outlines serve every position of a slider. `outputs.py` merges homes that touch into one outline, 17,000 in total with
190,000 points. For a large distance most homes make no difference, because others are nearer to the edge. Every outline
therefore has a `reach`, and the map skips it for greater distances.
