# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""Input data: collecting it once from PDOK and the source files, and reading the stored result.

Everything the calculation needs is stored in `inputs/`, so it runs without the source files and without internet: one
FlatGeobuf file per layer, a table with the zoning, and a grid with the free ground in every cell. `inputs/sources.json`
lists the source of every file, with the SHA-256 of the data files.
"""

import hashlib
import json
import shutil
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmium
import pandas as pd
import shapely
import structlog

from settings import Config
from webmap import child_places, measures, network, pdok, places

logger = structlog.get_logger(__name__)

ZONING = Config.PATH_INPUTS / "zoning.csv"
FREE_GROUND = Config.PATH_INPUTS / "free_ground.asc"  # an ASCII grid, which QGIS opens as a raster
BACKGROUND = Config.PATH_INPUTS / "background.webp"
SOURCES = Config.PATH_INPUTS / "sources.json"

CBS_COLUMNS = {"aantal_inwoners": "residents", "aantal_inwoners_0_tot_15_jaar": "children"}
# Colours of the groups in Config.MIXED_USE on the zoning map of PDOK
COLOURS_MIXED_USE = ((255, 200, 190), (255, 190, 135))


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def layer_file(layer: str) -> Path:
    return Config.PATH_INPUTS / f"{layer}.fgb"


def read(layer: str) -> gpd.GeoDataFrame:
    return gpd.read_file(layer_file(layer))


def zoning_groups(kind: str, keys: pd.Series) -> np.ndarray:
    """Main group in the zoning plan for buildings (kind 'building', by building_id) or cells ('cell', by 'column-row').
    Empty where no adopted plan was found, and for cells without mixed-use area on the map."""
    table = pd.read_csv(ZONING, keep_default_na=False, dtype={"key": str})
    return keys.map(table[table["kind"] == kind].set_index("key")["group"]).fillna("").to_numpy(str)


def free_ground(numbers: pd.Series) -> np.ndarray:
    """The ground without a street, water or a building in these cells, in m2."""
    return np.loadtxt(FREE_GROUND, int, skiprows=6).ravel()[numbers]


def check() -> dict:
    """Check that the stored input files are the ones described in sources.json. Returns the content of that file."""
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    hashes = {name: file["sha256"] for name, file in sources["files"].items() if "sha256" in file}
    different = [name for name, value in hashes.items() if sha256(Config.PATH_INPUTS / name) != value]
    if different:
        raise ValueError(f"Input differs from sources.json: {different}")
    return sources


def box_around(margin: int = Config.MARGIN) -> tuple[int, int, int, int]:
    xmin, ymin, xmax, ymax = Config.AREA
    return xmin - margin, ymin - margin, xmax + margin, ymax + margin


def _current(features: gpd.GeoDataFrame) -> pd.Series:
    """The BGT service also returns old versions."""
    return features["eind_registratie"].isna()


def _green(area: shapely.Geometry) -> gpd.GeoDataFrame:
    """The green areas in the BGT that are used: without a clear view (`dense`), or a play field that is named in the
    settings."""

    def dense(green: gpd.GeoDataFrame) -> pd.Series:
        kind, plus = (green[k].fillna("") for k in ("fysiek_voorkomen", "plus_fysiek_voorkomen"))
        shrubs = (kind == "groenvoorziening") & plus.isin(Config.DENSE_GREEN_PLUS)
        return kind.isin(Config.DENSE_GREEN) | shrubs

    def needed(green: gpd.GeoDataFrame) -> pd.Series:
        return _current(green) & (dense(green) | green["lokaal_id"].isin(Config.PLAY_FIELDS_BGT))

    green = pdok.features(Config.BGT.format(layer="begroeidterreindeel"), area, "lokaal_id", 500, needed)
    names = {"lokaal_id": "local_id", "fysiek_voorkomen": "kind", "plus_fysiek_voorkomen": "plus_kind"}
    return green.rename(columns=names)[[*names.values(), "geometry"]].assign(dense=dense(green))


def _near(green: gpd.GeoDataFrame, municipality: shapely.Geometry) -> gpd.GeoDataFrame:
    """The green within the circle of any place in the municipality. The BGT draws an arc as many short pieces. Without
    the corners that matter less than a millimetre the file is half the size."""
    near = green[shapely.dwithin(green.geometry.values, municipality, Config.SURROUNDINGS_RADIUS + Config.CELL)]
    return near.set_geometry(near.simplify(0.001))


def _light_poles(municipality: shapely.Geometry) -> gpd.GeoDataFrame:
    """The light poles in the BGT that light a place in the municipality."""

    def light(poles: gpd.GeoDataFrame) -> pd.Series:
        return _current(poles) & (poles["plus_type"] == Config.LIGHT_POLE)

    area = municipality.buffer(Config.LIGHT_RANGE)
    poles = pdok.features(Config.BGT.format(layer="paal"), area, "lokaal_id", 1000, light)
    poles = poles[poles.intersects(area)]
    return poles.rename(columns={"lokaal_id": "local_id"})[["local_id", "geometry"]]


def _free_ground(municipality: shapely.Geometry) -> np.ndarray:
    """The ground without a street, water or a building in every cell of the complete grid, in m2, according to the BGT.
    Cells outside the municipality are -1."""

    def existing(features: gpd.GeoDataFrame) -> pd.Series:
        return _current(features) & (features["status"] == Config.BGT_EXISTS)

    area = municipality.buffer(Config.CELL)
    urls = [Config.BGT.format(layer=layer) for layer in Config.TAKEN_GROUND]
    taken = [shape for url in urls for shape in pdok.features(url, area, "lokaal_id", 500, existing).geometry]
    free = measures.free_ground(taken)
    inside = np.isin(np.arange(free.size), places.grid_cells(municipality)["number"])
    return np.where(inside.reshape(free.shape), free, -1)


def _write_grid(path: Path, grid: np.ndarray) -> None:
    """One whole number per cell of the complete grid, as an ASCII grid."""
    rows, columns = grid.shape
    corner = f"xllcorner {Config.AREA[0]}\nyllcorner {Config.AREA[1]}"
    header = f"ncols {columns}\nnrows {rows}\n{corner}\ncellsize {Config.CELL}\nNODATA_value -1"
    np.savetxt(path, grid, "%d", header=header, comments="")


def _cbs_squares(cbs_file: Path, area: shapely.Geometry) -> gpd.GeoDataFrame:
    """CBS squares of 100 m, 2025. A suppressed value is negative."""
    cbs = gpd.read_file(cbs_file, bbox=area.bounds, columns=["crs28992res100m", *CBS_COLUMNS])
    cbs = cbs[cbs.intersects(area)]
    return cbs.rename(columns={"crs28992res100m": "square", **CBS_COLUMNS})


def _zoning(buildings: gpd.GeoDataFrame, addresses: gpd.GeoDataFrame, municipality: shapely.Geometry) -> pd.DataFrame:
    """Zoning at the address point of every building, and at the centre of the grid cells in or on the edge of an area
    that has the colour of a mixed-use area on the zoning map. For buildings that take part as one it is the point of
    the first address, because the point (x, y) between them lies on the street."""
    address = addresses.set_index("address_id").geometry[buildings["address_id"].str.split(places.AND).str[0]]
    cells = places.grid_cells(municipality)
    columns, _ = places.grid_size()
    xmin, _, _, ymax = Config.AREA
    x, y = pdok.zoning_with_colour(municipality, COLOURS_MIXED_USE)
    numbers = np.unique(((ymax - y) // Config.CELL) * columns + (x - xmin) // Config.CELL)
    cells = cells[cells["number"].isin(numbers)]
    at_address = {"kind": "building", "key": buildings["building_id"], "x": address.x.values, "y": address.y.values}
    in_cell = {"kind": "cell", "key": places.cell_name(cells), "x": cells["x"], "y": cells["y"]}
    points = pd.concat([pd.DataFrame(at_address), pd.DataFrame(in_cell)], ignore_index=True)
    logger.info("Asking for the zoning", buildings=len(buildings), cells=len(cells))
    return points.join(pd.DataFrame(pdok.zoning_at_points(zip(points["x"], points["y"], strict=True))))


def _osm_date(osm_file: Path) -> str:
    """The day up to which OpenStreetMap is in the file."""
    with osmium.io.Reader(str(osm_file)) as reader:
        return reader.header().get("osmosis_replication_timestamp")[:10]


def prepare(osm_file: Path, cbs_file: Path) -> None:
    """Fill `inputs/` from PDOK and the two source files. The points of the report stay as they are: the candidate
    locations, and the schools and child care in the town of Ede."""
    candidates, previous_schools = read("candidate_locations"), read("schools_childcare")
    border = pdok.municipality(Config.MUNICIPALITY)
    municipality = border.geometry.union_all()
    area = municipality.buffer(Config.MARGIN).simplify(10)
    bag_buildings = pdok.features(Config.BAG.format(layer="pand"), area, "identificatie", 1000)
    units = pdok.features(Config.BAG.format(layer="verblijfsobject"), area, "identificatie", 1000)
    addresses = places.addresses_with_building(units, bag_buildings)
    green = _green(area)
    osm = child_places.from_osm(osm_file, area)
    schools = child_places.schools_and_child_care(previous_schools, osm, area)
    buildings = places.candidate_buildings(addresses, bag_buildings, schools.geometry, Config.TAKE_PART_ANYWAY)
    buildings = buildings[shapely.intersects_xy(municipality, buildings["x"], buildings["y"])]
    layers = {
        "municipality": border,
        "buildings": buildings,
        "homes": places.homes(addresses, bag_buildings),
        "cbs_squares_2025": _cbs_squares(cbs_file, area),
        "schools_childcare": schools,
        "play_places": child_places.play_places(osm, green),
        "dense_green": _near(green[green["dense"]], municipality)[["kind", "plus_kind", "geometry"]],
        "natura2000": pdok.natura2000(area.bounds).clip(area),
        "walking_network": network.streets_from_osm(osm_file, municipality.buffer(Config.MARGIN_NETWORK)),
        "candidate_locations": candidates,
        "light_poles": _light_poles(municipality),
    }
    zoning = _zoning(buildings, addresses, municipality)
    ground = _free_ground(municipality)
    background = pdok.background(box_around(), Config.BACKGROUND_ZOOM)

    # Only now that everything is there, replace the previous input.
    shutil.rmtree(Config.PATH_INPUTS, ignore_errors=True)
    Config.PATH_INPUTS.mkdir()
    for layer, gdf in layers.items():
        gdf.to_file(layer_file(layer), driver="FlatGeobuf")
        logger.info("Layer written", layer=layer, n=len(gdf))
    zoning.to_csv(ZONING, index=False)
    _write_grid(FREE_GROUND, ground)
    background.save(BACKGROUND, quality=50, method=6)

    today = date.today().isoformat()
    osm_source = f"OpenStreetMap, {osm_file.name} (sha256 {sha256(osm_file)})"
    source = {
        layer_file("municipality"): f"Bestuurlijke gebieden, Kadaster, PDOK ({today})",
        layer_file("buildings"): f"BAG, Kadaster, PDOK ({today})",
        layer_file("homes"): f"BAG, Kadaster, PDOK ({today})",
        layer_file("cbs_squares_2025"): f"CBS, {cbs_file.name} (sha256 {sha256(cbs_file)})",
        layer_file("schools_childcare"): "Town of Ede: the points of the report (DUO, LRK, OpenStreetMap). Other "
        f"towns: DUO and Landelijk Register Kinderopvang ({today}), address point from PDOK, and {osm_source}",
        layer_file("play_places"): f"{osm_source}, and BGT, PDOK ({today})",
        layer_file("dense_green"): f"BGT, PDOK ({today})",
        layer_file("natura2000"): f"Natura 2000, RVO, PDOK ({today})",
        layer_file("walking_network"): osm_source,
        layer_file("candidate_locations"): "Gemeente Ede, Bijlage 3 Beoordeling longlist nachtopvang (12 December "
        "2025). Points: the report",
        layer_file("light_poles"): f"BGT, PDOK ({today})",
        ZONING: f"PDOK Ruimtelijke plannen, enkelbestemming, most recently adopted plan at every point ({today})",
        FREE_GROUND: f"BGT, PDOK ({today})",
    }
    sources = {
        "dates": {"fetched": today, "osm": _osm_date(osm_file)},
        "selection": places.selection_steps(addresses, bag_buildings, buildings, municipality),
        "files": {path.name: {"source": text, "sha256": sha256(path)} for path, text in source.items()},
    }
    # Without a hash: storage services may add a label to images.
    sources["files"][BACKGROUND.name] = {"source": f"BRT Achtergrondkaart grijs, Kadaster, PDOK, CC BY 4.0 ({today})"}
    SOURCES.write_text(json.dumps(sources, indent=2, ensure_ascii=False), encoding="utf-8")
