# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""Writing the results: the data file of the web map, the map as one file, and the files for QGIS.

The web map gets no addresses and no BAG numbers of the buildings. Those are only in inputs/ and in the files for QGIS.
The layer with the locations on the list of the municipality does have names.
"""

import base64
import gzip
import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import rasterio
import shapely
import structlog

from settings import Config
from webmap import inputs, pdok, places
from webmap.measures import CBS_MEASURES
from webmap.network import Connections, WalkingNetwork

if TYPE_CHECKING:
    from main import Result

logger = structlog.get_logger(__name__)

DATA_FILE = Config.PATH_WEB / "data.js"
SINGLE_FILE = "zoekkaart-nachtopvang-ede.html"
COUNTS = [f"{column}_{radius}m{bound}" for column, radius in CBS_MEASURES for bound in ("", "_max")]
COLUMNS = ["home_m", "mixed_use", *COUNTS, "school_childcare_m", "play_place_m", "green_ha", "nature"]


def rounded(measures: pd.DataFrame, home_decimals: int) -> pd.DataFrame:
    """The numbers as the map shows and compares them, so that a place never seems to meet a limit that it fails.
    A distance beyond the maximum becomes the maximum + 1."""
    result = pd.DataFrame(index=measures.index)
    result["home_m"] = measures["home_m"].clip(upper=Config.HOME_DISTANCE_MAX + 1).round(home_decimals)
    if not home_decimals:
        result["home_m"] = result["home_m"].astype(int)
    for column in ("school_childcare_m", "play_place_m"):
        result[column] = np.rint(measures[column].clip(upper=Config.CHILD_PLACE_DISTANCE_MAX + 1)).astype(int)
    for column in COUNTS:
        result[column] = np.rint(measures[column]).astype(int)
    result["green_ha"] = (measures["green_m2"] / 10_000).round(1)
    for column in ("mixed_use", "nature"):
        result[column] = measures[column].astype(int)
    return result[COLUMNS]


def _uses(functions: str) -> list[str]:
    """The uses of an address as words for the visitor, for example ["winkel", "wonen"]."""
    words = functions.replace("woonfunctie", "wonen").replace("gebruiksfunctie", "").replace("functie", "")
    return [word.strip() for word in words.split(",")]


def _numbers(column: pd.Series) -> list:
    """Whole numbers without a decimal point, to keep the file small."""
    return [int(v) if v == int(v) else v for v in column.tolist()]


def _runs(numbers: np.ndarray) -> list[int]:
    """Increasing cell numbers as runs: first number, length, first number, length, ..."""
    breaks = np.flatnonzero(np.diff(numbers) != 1) + 1
    start = np.concatenate(([0], breaks))
    end = np.concatenate((breaks, [len(numbers)]))
    return np.column_stack((numbers[start], end - start)).ravel().tolist()


def _steps(line: shapely.Geometry | np.ndarray, size: float = 0.1) -> np.ndarray:
    """Coordinates in whole steps of `size` metres from the south-west corner of the study area."""
    return np.rint((shapely.get_coordinates(line) - Config.AREA[:2]) / size).astype(int)


def _rings(shape: shapely.Geometry) -> list[list[int]]:
    """Outline and holes of all parts, in decimetres. Every point after the first one is relative to the point before
    it. The closing point is left out."""
    parts = shapely.get_parts(shape)
    rings = (_steps(ring)[:-1] for part in parts for ring in (part.exterior, *part.interiors))
    return [np.diff(points, axis=0, prepend=np.zeros((1, 2), int)).ravel().tolist() for points in rings]


def _points(shapes: gpd.GeoSeries) -> list[tuple[float, float]]:
    return [(round(p.x, 1), round(p.y, 1)) for p in shapes.centroid]


def merged(shapes: np.ndarray, gap: float = 0.1) -> np.ndarray:
    """Polygons that touch each other, or nearly, as one polygon without the walls in between."""
    wide = shapely.buffer(shapes, gap / 2, join_style="mitre")
    touching = nx.Graph()
    touching.add_nodes_from(range(len(shapes)))
    touching.add_edges_from(shapely.STRtree(wide).query(wide, predicate="intersects").T.tolist())
    groups = [np.fromiter(group, int) for group in nx.connected_components(touching)]
    with ThreadPoolExecutor() as pool:
        unions = np.array(list(pool.map(lambda group: shapely.union_all(wide[group]), groups)), dtype=object)
    return shapely.buffer(unions, -gap / 2, join_style="mitre")


def outlines(shapes: gpd.GeoSeries, reach: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """The outlines of shapes as arrays, for the map to draw distances from: the number of points of every outline, and
    every point relative to the one before it, in steps of OUTLINE_STEP. A point is an outline of one point, and a hole
    has a negative number of points. Shapes with a `reach` come in order of it, see `_home_outlines`."""
    simple = shapely.simplify(shapes.values, Config.OUTLINE_TOLERANCE)
    parts = gpd.GeoDataFrame(geometry=simple, crs=Config.CRS).assign(reach=0 if reach is None else reach)
    parts = parts.explode(ignore_index=True)
    # Small steps from one shape to the next
    parts = parts.iloc[np.lexsort((parts.hilbert_distance(), -parts["reach"]))]
    steps, points, reaches = [], [], []
    for part, reach_part in zip(parts.geometry, parts["reach"], strict=True):
        for nr, ring in enumerate((part.exterior, *part.interiors) if part.geom_type == "Polygon" else (part,)):
            ring_steps = _steps(ring, Config.OUTLINE_STEP)
            steps.append(ring_steps[:-1] if len(ring_steps) > 1 else ring_steps)
            points.append(-len(steps[-1]) if nr else len(steps[-1]))
            reaches.append(reach_part)
    relative = np.diff(np.concatenate(steps), axis=0, prepend=np.zeros((1, 2), int))
    result = {"points": np.array(points), "dx": relative[:, 0], "dy": relative[:, 1]}
    return result if reach is None else {**result, "reach": np.array(reaches)}


def _home_outlines(
    homes: gpd.GeoDataFrame, municipality: shapely.Geometry, cells: gpd.GeoDataFrame
) -> dict[str, np.ndarray]:
    """The homes that matter for a place in the municipality, merged per block, with their reach: the greatest distance
    for which the map needs them.

    To show everything within 200 m of a home, a home in the middle of a town makes no difference. The map fills the
    cells that are too close as a whole, and draws only the homes that can be the nearest one at the edge."""
    shapely.prepare(municipality)
    near = homes.geometry[shapely.dwithin(municipality, homes.geometry.values, Config.HOME_DISTANCE_MAX)]
    is_point = near.geom_type == "Point"
    shapes = np.array([*merged(near[~is_point].values), *near[is_point]], dtype=object)
    diagonal = np.sqrt(2) * Config.CELL
    (_, nearest), distances = shapely.STRtree(shapes).query_nearest(
        shapely.points(cells["x"], cells["y"]),
        max_distance=Config.HOME_DISTANCE_MAX + diagonal,
        return_distance=True,
        all_matches=False,
    )
    farthest = np.zeros(len(shapes))
    np.maximum.at(farthest, nearest, distances)
    # One diagonal because a cell is only filled when it is too close as a whole, and half of one because the distance
    # was measured from the centres of the cells.
    reach = np.minimum(np.ceil((farthest + 1.5 * diagonal) / Config.CELL) * Config.CELL, Config.HOME_DISTANCE_MAX)
    return outlines(gpd.GeoSeries(shapes), reach.astype(int))


def pack(arrays: dict[str, np.ndarray]) -> dict:
    """Arrays of numbers for the browser: each in the smallest type that fits, one after the other and compressed.
    First all lowest bytes of an array, then all bytes above those, and so on, because that compresses better. The
    browser unpacks them in unpack.js."""
    contents, parts = [], []
    for name, array in arrays.items():
        array = np.asarray(array)
        if array.dtype.kind == "f":
            dtype = np.dtype("<f4")
        else:
            lowest, highest = int(array.min(initial=0)), int(array.max(initial=0))
            dtypes = ("<u1", "<u2", "<u4") if lowest >= 0 else ("<i1", "<i2", "<i4")
            limits = ((d, np.iinfo(d)) for d in dtypes)
            dtype = next(np.dtype(d) for d, limit in limits if limit.min <= lowest and highest <= limit.max)
        type_js = {"u": "Uint", "i": "Int", "f": "Float"}[dtype.kind] + f"{8 * dtype.itemsize}Array"
        contents.append([name, type_js, len(array)])
        parts.append(array.astype(dtype).view(np.uint8).reshape(-1, dtype.itemsize).T.tobytes())
    return {"contents": contents, "gzip": base64.b64encode(gzip.compress(b"".join(parts), 9, mtime=0)).decode()}


def _bit_numbers(bits: int) -> list[int]:
    return [i for i in range(bits.bit_length()) if bits >> i & 1]


def _connections(connections: Connections, decimals: int) -> tuple[dict[str, np.ndarray], list]:
    """The connection of places to the streets. The schools along the last piece are the same for many places, so each
    combination is listed once."""
    combinations = {piece: i for i, piece in enumerate(dict.fromkeys(connections.pieces.values()))}

    def rounded_to(values: np.ndarray) -> np.ndarray:
        return values.round(decimals) if decimals else np.rint(values).astype(int)

    arrays = {
        "street": connections.street,
        "along": rounded_to(connections.along),
        "straight": rounded_to(connections.straight),
        "piece_place": np.array(list(connections.pieces), int),
        "piece_combination": np.array([combinations[piece] for piece in connections.pieces.values()], int),
    }
    return arrays, [[_bit_numbers(bits) for bits in piece] for piece in combinations]


def _streets(streets: gpd.GeoDataFrame, network: WalkingNetwork) -> tuple[dict[str, np.ndarray], dict]:
    """The streets: junctions at both ends, length, and the points in between relative to the point before."""
    points = [_steps(line) for line in streets.geometry]
    junction = np.zeros((max(network.first.max(), network.second.max()) + 1, 2), int)
    junction[network.first] = [p[0] for p in points]
    junction[network.second] = [p[-1] for p in points]
    between = np.concatenate([np.diff(p[:-1], axis=0) for p in points])
    arrays = {
        "junction_x": junction[:, 0],
        "junction_y": junction[:, 1],
        "first": network.first,
        "second": network.second,
        "length": network.length,
        "points_between": np.array([len(p) - 2 for p in points]),
        "dx": between[:, 0],
        "dy": between[:, 1],
    }
    return arrays, {str(street): _bit_numbers(bits) for street, bits in network.street_bits.items()}


def map_data(result: "Result", sources: dict) -> dict:
    """The content of data.js. `sources` is the content of inputs/sources.json."""
    buildings, cells, layers = result.buildings, result.cells, result.layers
    municipality = layers["municipality"].geometry.union_all()
    cell_values, building_values = rounded(cells, 0), rounded(buildings, 1)
    candidates = layers["candidate_locations"].sort_values("name")
    columns, rows = places.grid_size()
    zoning = sorted(set(buildings["zoning_group"]))
    uses = sorted(set(buildings["use"]))
    cell_connections, cell_combinations = _connections(result.cell_connections, 0)
    building_connections, building_combinations = _connections(result.building_connections, 2)
    streets, street_schools = _streets(layers["walking_network"], result.network)
    cell_values["green_ha"] = (cell_values["green_ha"] * 10).round().astype(int)  # tenths, unpacked in the browser
    groups = {
        "cells": {**{k: cell_values[k] for k in COLUMNS}, "free_m2": cells["free_m2"], **cell_connections},
        "streets": streets,
        "homes": _home_outlines(layers["homes"], municipality, cells),
        "playPlaces": outlines(layers["play_places"].geometry),
        "lightPoles": outlines(layers["light_poles"].geometry),
    }
    return {
        "dates": sources["dates"],
        "existingBuildings": sources["selection"]["existing"],
        "corner": Config.AREA[:2],
        "border": [_rings(part) for part in shapely.get_parts(municipality.simplify(5))],
        "dayShelter": [round(v, 2) for v in Config.DAY_SHELTER],
        "background": [round(v, 2) for v in pdok.background_tiles(inputs.box_around(), Config.BACKGROUND_ZOOM)[2]],
        "metresPerMinute": Config.SPEED_KMH * 1000 / 60,
        "required": {
            "minutes": Config.MINUTES_REQUIRED,
            "home": Config.HOME_DISTANCE_REQUIRED,
            "floorArea": Config.FLOOR_AREA_REQUIRED,
        },
        "maximum": {
            "minutes": Config.MINUTES_MAX,
            "home": Config.HOME_DISTANCE_MAX,
            "childPlace": Config.CHILD_PLACE_DISTANCE_MAX,
            "playField": Config.PLAY_FIELD_MAX,
        },
        "route": {
            "count": Config.ROUTES,
            "theta": Config.ROUTE_THETA,
            "overlapDistance": Config.ROUTE_OVERLAP_DISTANCE,
            "detour": Config.ROUTE_DETOUR,
            "buffer": Config.ROUTE_BUFFER,
        },
        "lightRange": Config.LIGHT_RANGE,
        "outlineStep": Config.OUTLINE_STEP,
        "cells": {
            "size": Config.CELL,
            "rows": rows,
            "columns": columns,
            "runs": _runs(cells["number"].to_numpy()),
            "combinations": cell_combinations,
        },
        "buildings": {
            "shape": [_rings(g) for g in buildings.geometry],
            "floor_area_m2": buildings["floor_area_m2"].tolist(),
            "dwellings_inside": buildings["dwellings_inside"].tolist(),
            "use": [uses.index(use) for use in buildings["use"]],
            "use_names": [_uses(use) for use in uses],
            "zoning": [zoning.index(group) for group in buildings["zoning_group"]],
            "zoning_names": zoning,
            **{k: _numbers(building_values[k]) for k in COLUMNS},
            "point": _points(gpd.GeoSeries(shapely.points(buildings["x"], buildings["y"]))),
            **{k: v.tolist() for k, v in building_connections.items()},
            "combinations": building_combinations,
        },
        "streets": {"schools": street_schools},
        "candidates": [
            {"nr": nr, "name": name, "point": point}
            for nr, name, point in zip(candidates["nr"], candidates["name"], _points(candidates.geometry), strict=True)
        ],
        "schools": _points(layers["schools_childcare"].geometry),
        "playPlaces": {"centre": _points(layers["play_places"].geometry)},
        "homes": {},
        "lightPoles": {},
        "arrays": pack({f"{group}.{k}": array for group, arrays in groups.items() for k, array in arrays.items()}),
    }


def write_data(data: dict, path: Path = DATA_FILE) -> None:
    shutil.copyfile(inputs.BACKGROUND, path.parent / inputs.BACKGROUND.name)
    header = "// Made by code/main.py. Do not edit by hand.\n"
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    path.write_text(f"{header}window.MAP_DATA = {text};\n", encoding="utf-8")
    logger.info("Data written", file=path.name, kb=path.stat().st_size // 1024)


def _data_uri(file: Path) -> str:
    media_type = {".woff2": "font/woff2", ".png": "image/png", ".webp": "image/webp"}[file.suffix]
    return f"data:{media_type};base64,{base64.b64encode(file.read_bytes()).decode()}"


def _css_with_files(css: Path) -> str:
    """A style sheet with its fonts and images inside."""
    reference = r"url\([\"']?(?!data:|#)([^)\"']+)[\"']?\)"
    return re.sub(reference, lambda m: f"url({_data_uri(css.parent / m[1])})", css.read_text(encoding="utf-8"))


def write_single_file(folder: Path, web: Path = Config.PATH_WEB) -> None:
    """The complete map as one HTML file that opens with a double click. Only the sharp background needs internet."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / SINGLE_FILE
    html = (web / "index.html").read_text(encoding="utf-8")
    html = re.sub(r'(<img [^>]*src=")(?!data:)([^"]+)', lambda m: m[1] + _data_uri(web / m[2]), html)
    html = re.sub(
        r'<link rel="stylesheet" href="([^"]+)">', lambda m: f"<style>\n{_css_with_files(web / m[1])}\n</style>", html
    )
    html = re.sub(
        r'<script src="([^"]+)"></script>',
        lambda m: (
            "<script>\n" + (web / m[1]).read_text(encoding="utf-8").replace("</script", "<\\/script") + "\n</script>"
        ),
        html,
    )
    if re.search(r'(?:src|href)="(?!https?:|#|data:)', html):
        raise ValueError("The single file still refers to a file next to it")
    path.write_text(html, encoding="utf-8")
    logger.info("Single file written", file=path.name, kb=path.stat().st_size // 1024)


def write_results(result: "Result", folder: Path) -> None:
    """All values for QGIS: the buildings with address and BAG number, and the cells as a GeoTIFF with one band per
    measure. "More than the maximum" is stored as an empty value here."""
    folder.mkdir(parents=True, exist_ok=True)
    buildings, cells = (
        gdf.assign(**gdf.select_dtypes("number").replace(np.inf, np.nan)) for gdf in (result.buildings, result.cells)
    )
    buildings.to_file(folder / "buildings.fgb", driver="FlatGeobuf")
    table = buildings.drop(columns="geometry").sort_values(["address", "building_id"]).round(1)
    table.to_csv(folder / "buildings.csv", index=False)

    measures = cells.drop(columns=["number", "column", "row", "x", "y", "geometry"])
    columns, rows = places.grid_size()
    xmin, _, _, ymax = Config.AREA
    with rasterio.open(
        folder / "cells.tif",
        "w",
        driver="GTiff",
        width=columns,
        height=rows,
        count=len(measures.columns),
        dtype="float32",
        nodata=np.nan,
        crs=Config.CRS,
        transform=rasterio.transform.from_origin(xmin, ymax, Config.CELL, Config.CELL),
        compress="deflate",
        predictor=3,
    ) as tif:
        for band, name in enumerate(measures.columns, 1):
            image = np.full(columns * rows, np.nan, np.float32)
            image[cells["number"]] = measures[name]
            tif.write(image.reshape(rows, columns), band)
            tif.set_band_description(band, name)
    logger.info("Results written", buildings=len(buildings), cells=len(cells))
