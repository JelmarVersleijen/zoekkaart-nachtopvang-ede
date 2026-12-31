# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""PDOK services: BAG and BGT (OGC API Features), zoning plans (WMS), municipal border and Natura 2000 (WFS), and
addresses (Locatieserver). Answers are kept on disk."""

import hashlib
import io
import json
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import numpy as np
import pandas as pd
import requests
import shapely
import structlog
from PIL import Image
from shapely import wkt
from tenacity import retry, stop_after_attempt, wait_exponential

from settings import Config

logger = structlog.get_logger(__name__)

Box = tuple[float, float, float, float]

_session = requests.Session()
_session.headers["User-Agent"] = Config.USER_AGENT
_session.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=Config.PARALLEL_REQUESTS))


@retry(stop=stop_after_attempt(5), wait=wait_exponential(min=2, max=30), reraise=True)
def fetch(url: str, params: dict | None = None) -> bytes:
    path = Config.PATH_CACHE / hashlib.sha256((url + json.dumps(params or {}, sort_keys=True)).encode()).hexdigest()
    if path.exists():
        return path.read_bytes()
    response = _session.get(url, params=params, timeout=120)
    response.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    unfinished = path.with_suffix(".part")
    unfinished.write_bytes(response.content)
    unfinished.rename(path)
    return response.content


def tiles(area: shapely.Geometry, size: int) -> list[Box]:
    """The tiles of `size` metres that touch an area."""
    xmin, ymin, xmax, ymax = (int(v // size) for v in area.bounds)
    boxes = [
        (x * size, y * size, (x + 1) * size, (y + 1) * size)
        for x in range(xmin, xmax + 1)
        for y in range(ymin, ymax + 1)
    ]
    touches = shapely.intersects(area, shapely.box(*np.transpose(boxes)))
    return [box for box, t in zip(boxes, touches, strict=True) if t]


def _tile_features(url: str, box: Box) -> list[dict]:
    """All features of an OGC API collection in one tile, following the 'next' links."""
    params: dict | None = {
        "f": "json",
        "bbox": ",".join(map(str, box)),
        "bbox-crs": Config.CRS_URI_RD,
        "crs": Config.CRS_URI_RD,
        "limit": 1000,
    }
    found, following = [], url
    while following:
        page = json.loads(fetch(following, params))
        found += page["features"]
        following = next((link["href"] for link in page.get("links", []) if link.get("rel") == "next"), None)
        params = None
    return found


def features(
    url: str,
    area: shapely.Geometry,
    key: str,
    size: int,
    keep: Callable[[gpd.GeoDataFrame], pd.Series] | None = None,
) -> gpd.GeoDataFrame:
    """The features of an OGC API collection in an area, each of them (by `key`) once. With `keep` only the ones for
    which it is true."""

    def part(tile: Box) -> gpd.GeoDataFrame | None:
        found = _tile_features(url, tile)
        if not found:
            return None
        gdf = gpd.GeoDataFrame.from_features(found, crs=Config.CRS)
        return gdf[keep(gdf)] if keep else gdf

    boxes = tiles(area, size)
    with ThreadPoolExecutor(Config.PARALLEL_REQUESTS) as pool:
        parts = [p for p in pool.map(part, boxes) if p is not None and len(p)]
    # A feature on the edge of a tile occurs in both tiles.
    result = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=Config.CRS).drop_duplicates(key)
    logger.info("PDOK", url=url, tiles=len(boxes), features=len(result))
    return result


def _wfs(url: str, layer: str, **extra: str) -> gpd.GeoDataFrame:
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": layer,
        "outputFormat": "application/json",
        "srsName": Config.CRS,
        **extra,
    }
    return gpd.GeoDataFrame.from_features(json.loads(fetch(url, params))["features"], crs=Config.CRS)


def natura2000(box: Box) -> gpd.GeoDataFrame:
    bbox = ",".join(map(str, box)) + ",urn:ogc:def:crs:EPSG::28992"
    areas = _wfs(Config.NATURA2000, "natura2000:natura2000", bbox=bbox)
    return areas.rename(columns={"naamN2K": "name"})[["name", "geometry"]]


def municipality(code: str) -> gpd.GeoDataFrame:
    condition = f"<PropertyName>code</PropertyName><Literal>{code}</Literal>"
    filter_ = f"<Filter><PropertyIsEqualTo>{condition}</PropertyIsEqualTo></Filter>"
    border = _wfs(Config.BOUNDARIES, "bestuurlijkegebieden:Gemeentegebied", filter=filter_)
    return border.rename(columns={"naam": "name"})[["name", "code", "geometry"]]


def address_point(query: str) -> shapely.Point | None:
    """The point of the first address that matches a query of the Locatieserver."""
    params = {"q": query, "fq": "type:adres", "rows": 1, "fl": "weergavenaam,centroide_rd"}
    found = json.loads(fetch(Config.ADDRESS_SEARCH, params))["response"]["docs"]
    return wkt.loads(found[0]["centroide_rd"]) if found else None


def _zoning_plans(request: str, box: Box, width: int, height: int, **extra: str | int) -> bytes:
    params = {
        "service": "WMS",
        "version": "1.3.0",
        "request": request,
        "layers": "enkelbestemming",
        "styles": "",
        "crs": Config.CRS,
        "bbox": ",".join(map(str, box)),
        "width": width,
        "height": height,
        **extra,
    }
    return fetch(Config.ZONING_PLANS, params)


def background_tiles(box: Box, zoom: int) -> tuple[range, range, Box]:
    """Columns and rows of the background tiles that cover an area, and the area they cover together."""
    west, north = Config.TILES_NORTHWEST
    size = Config.TILE * Config.TILES_PIXEL / 2**zoom
    columns = range(int((box[0] - west) // size), int((box[2] - west) // size) + 1)
    rows = range(int((north - box[3]) // size), int((north - box[1]) // size) + 1)
    x0, y1 = west + columns.start * size, north - rows.start * size
    return columns, rows, (x0, y1 - len(rows) * size, x0 + len(columns) * size, y1)


def background(box: Box, zoom: int) -> Image.Image:
    """The grey background map (BRT Achtergrondkaart) as one image, for the area of `background_tiles`."""
    columns, rows, _ = background_tiles(box, zoom)
    positions = [(x, y) for x in columns for y in rows]
    with ThreadPoolExecutor(Config.PARALLEL_REQUESTS) as pool:
        images = list(pool.map(lambda t: fetch(Config.BACKGROUND.format(z=zoom, x=t[0], y=t[1])), positions))
    whole = Image.new("RGB", (len(columns) * Config.TILE, len(rows) * Config.TILE))
    for (x, y), image in zip(positions, images, strict=True):
        corner = ((x - columns.start) * Config.TILE, (y - rows.start) * Config.TILE)
        whole.paste(Image.open(io.BytesIO(image)).convert("RGB"), corner)
    return whole


def zoning_with_colour(
    area: shapely.Geometry, colours: Sequence[tuple[int, int, int]], pixel: int = 2
) -> tuple[np.ndarray, np.ndarray]:
    """Centres (x, y) of the pixels that have one of these colours on the map image of the zoning plans. Older plans can
    lie on top of newer ones there, so use it only to find out where to look with `zoning_at`."""

    def part(tile: Box) -> tuple[np.ndarray, np.ndarray]:
        xmin, ymin, xmax, ymax = tile
        png = _zoning_plans("GetMap", tile, (xmax - xmin) // pixel, (ymax - ymin) // pixel, format="image/png")
        image = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
        row, column = np.nonzero(np.any([(image == colour).all(axis=2) for colour in colours], axis=0))
        return xmin + (column + 0.5) * pixel, ymax - (row + 0.5) * pixel

    with ThreadPoolExecutor(Config.PARALLEL_REQUESTS) as pool:
        parts = list(pool.map(part, tiles(area, 1000 * pixel)))
    return tuple(np.concatenate(v) for v in zip(*parts, strict=True))


def zoning_at(point: tuple[float, float]) -> dict:
    """Main group, name and date of the zoning at a point, according to the most recently adopted plan."""
    x, y = (round(v, 2) for v in point)
    info = {"query_layers": "enkelbestemming", "info_format": "application/json", "feature_count": 20, "i": 50, "j": 50}
    response = json.loads(_zoning_plans("GetFeatureInfo", (x - 1, y - 1, x + 1, y + 1), 101, 101, **info))
    adopted = [f["properties"] for f in response["features"] if "ontwerp" not in f["properties"]["planstatus"]]
    if not adopted:
        return {"group": "", "zoning": "", "date": ""}
    plan = max(adopted, key=lambda p: p["datum"])
    return {"group": plan["bestemmingshoofdgroep"], "zoning": plan["naam"], "date": plan["datum"]}


def zoning_at_points(points: Iterable[tuple[float, float]]) -> list[dict]:
    with ThreadPoolExecutor(Config.PARALLEL_REQUESTS) as pool:
        return list(pool.map(zoning_at, points))
