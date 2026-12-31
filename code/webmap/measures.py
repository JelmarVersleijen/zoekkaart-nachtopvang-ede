# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""The numbers behind the sliders, for buildings and for grid cells.

Buildings are measured as in the report: homes facade to facade, all other distances and circles from the
address point. A grid cell takes the place of a building of about 25 by 25 m: homes from the edge of the cell, the rest
from its centre. Circles around cells give the same result as around an address point, but are computed as a moving
window, because there are hundreds of thousands of cells. The walking distance is in network.py.
"""

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio.features
import shapely

from settings import Config
from webmap.places import AND, grid_size


def circles(points: np.ndarray, radius: float) -> np.ndarray:
    return shapely.buffer(points, radius, quad_segs=32)


def distance_to(shapes: np.ndarray, targets: gpd.GeoSeries, maximum: int) -> np.ndarray:
    """Distance (m) from every shape to the nearest target, infinite beyond the maximum."""
    result = np.full(len(shapes), np.inf)
    (numbers, _), distances = shapely.STRtree(targets.values).query_nearest(
        shapes, max_distance=maximum + 1, return_distance=True, all_matches=False
    )
    result[numbers] = distances
    return result


def homes_near_buildings(buildings: gpd.GeoDataFrame, homes: gpd.GeoDataFrame) -> pd.DataFrame:
    """Facade to facade: distance to the nearest dwelling in another building, and the number of dwellings within 25, 50
    and 100 m (tables in the report). `home_m` is 0 when there are dwellings in the building itself."""
    tree = shapely.STRtree(homes.geometry.values)
    pairs = tree.query(buildings.geometry.values, predicate="dwithin", distance=Config.HOME_DISTANCE_MAX + 1)
    own_numbers = buildings["building_id"].str.split(AND).values[pairs[0]]
    home_numbers = homes["building_id"].values[pairs[1]]
    pair = pd.DataFrame(
        {
            "building": pairs[0],
            "own": [number in own for number, own in zip(home_numbers, own_numbers, strict=True)],
            "dwellings": homes["dwellings"].values[pairs[1]],
            "distance": shapely.distance(buildings.geometry.values[pairs[0]], homes.geometry.values[pairs[1]]),
        }
    )
    pair = pair[~pair["own"]]
    result = pd.DataFrame(index=range(len(buildings)))
    result["facade_m"] = pair.groupby("building")["distance"].min().reindex(result.index, fill_value=np.inf)
    result["home_m"] = result["facade_m"].where(buildings["dwellings_inside"].values == 0, 0.0)
    for radius in (25, 50, 100):
        count = pair[pair["distance"] <= radius].groupby("building")["dwellings"].sum()
        result[f"dwellings_{radius}m"] = count.reindex(result.index, fill_value=0).astype(int)
    return result


def cbs_around_points(
    squares: gpd.GeoDataFrame, points: np.ndarray, radius: float, column: str
) -> tuple[np.ndarray, np.ndarray]:
    """Area-weighted sum of a CBS count within a circle around every point, with suppressed values as 0 and as
    CBS_SUPPRESSED_MAX."""
    shapes = circles(points, radius)
    nr, square = shapely.STRtree(squares.geometry.values).query(shapes, predicate="intersects")
    area = squares.geometry.values[square]
    part = shapely.area(shapely.intersection(area, shapes[nr])) / shapely.area(area)
    value = squares[column].to_numpy(float)[square]
    low, high = (np.where(value < 0, suppressed, value) * part for suppressed in (0, Config.CBS_SUPPRESSED_MAX))
    return np.bincount(nr, low, len(points)), np.bincount(nr, high, len(points))


def _cbs_grid(squares: gpd.GeoDataFrame, column: str, edge: int) -> tuple[np.ndarray, np.ndarray]:
    """The CBS counts as an array (rows from north to south), `edge` squares wider than the study area on every side."""
    xmin, ymin, xmax, ymax = Config.AREA
    shape = ((ymax - ymin) // 100 + 2 * edge, (xmax - xmin) // 100 + 2 * edge)
    bounds = squares.geometry.bounds
    k = ((bounds["minx"] - xmin) / 100 + edge).round().astype(int).to_numpy()
    r = ((ymax - bounds["maxy"]) / 100 + edge).round().astype(int).to_numpy()
    inside = (r >= 0) & (r < shape[0]) & (k >= 0) & (k < shape[1])
    value = squares[column].to_numpy(float)[inside]
    low, high = np.zeros(shape), np.zeros(shape)
    low[r[inside], k[inside]] = np.where(value < 0, 0, value)
    high[r[inside], k[inside]] = np.where(value < 0, Config.CBS_SUPPRESSED_MAX, value)
    return low, high


def cbs_around_cells(squares: gpd.GeoDataFrame, radius: float, column: str) -> tuple[np.ndarray, np.ndarray]:
    """`cbs_around_points` for the centre of every cell of the complete grid. A cell has one of 16 positions within its
    CBS square, and all cells in the same position share the same weights."""
    xmin, ymin, xmax, ymax = Config.AREA
    n = 100 // Config.CELL
    edge = int(radius // 100) + 1
    low, high = _cbs_grid(squares, column, edge)
    rows, columns = (ymax - ymin) // 100, (xmax - xmin) // 100
    result = np.zeros((2, rows * n, columns * n))
    for dr in range(n):
        for dk in range(n):
            shape = circles(shapely.Point((dk + 0.5) * Config.CELL, -(dr + 0.5) * Config.CELL), radius)
            for r in range(-edge, edge + 1):
                for k in range(-edge, edge + 1):
                    square = shapely.box(k * 100, -(r + 1) * 100, (k + 1) * 100, -r * 100)
                    weight = square.intersection(shape).area / square.area
                    if weight:
                        window = np.s_[edge + r : edge + r + rows, edge + k : edge + k + columns]
                        result[0, dr::n, dk::n] += weight * low[window]
                        result[1, dr::n, dk::n] += weight * high[window]
    return result[0].ravel(), result[1].ravel()


def green_around_points(green: gpd.GeoDataFrame, points: np.ndarray, radius: float) -> np.ndarray:
    """Area (m2) of the green within a circle around every point; overlapping areas count once."""
    shapes = circles(points, radius)
    nr, area = shapely.STRtree(green.geometry.values).query(shapes, predicate="intersects")
    parts = shapely.intersection(green.geometry.values[area], shapes[nr])
    per_point = [parts[nr == i] for i in range(len(points))]
    with ThreadPoolExecutor() as pool:
        return shapely.area(list(pool.map(shapely.union_all, per_point)))


def green_around_cells(green: gpd.GeoDataFrame, radius: float) -> np.ndarray:
    """`green_around_points` for the centre of every cell of the complete grid, counted in pixels of GREEN_PIXEL m."""
    pixel = Config.GREEN_PIXEL
    if (Config.CELL // pixel) % 2 == 0:
        raise ValueError("The centre of a cell has to be the centre of a pixel")
    xmin, ymin, xmax, ymax = Config.AREA
    edge = int(radius // pixel) + 1
    margin = edge * pixel
    x = np.arange(xmin - margin + pixel / 2, xmax + margin, pixel)
    y = np.arange(ymax + margin - pixel / 2, ymin - margin, -pixel)
    image = np.zeros((len(y), len(x)), np.float32)
    shapely.prepare(green.geometry.values)
    for area in green.geometry.values:
        x0, y0, x1, y1 = area.bounds
        k0, k1 = np.searchsorted(x, (x0, x1))
        r0, r1 = np.searchsorted(-y, (-y1, -y0))
        if k1 > k0 and r1 > r0:
            xx, yy = np.meshgrid(x[k0:k1], y[r0:r1])
            image[r0:r1, k0:k1] = np.maximum(image[r0:r1, k0:k1], shapely.contains_xy(area, xx, yy))
    # Sum over a disc: one row of the disc at a time, as the difference of two running totals.
    total = np.cumsum(np.pad(image, ((0, 0), (1, 0))), axis=1, dtype=np.float32)  # whole numbers, so exact
    step = Config.CELL // pixel
    r = np.arange((ymax - ymin) // Config.CELL) * step + edge + step // 2
    k = np.arange((xmax - xmin) // Config.CELL) * step + edge + step // 2
    result = np.zeros((len(r), len(k)))
    for dr in range(-edge + 1, edge):
        half = int(np.sqrt(radius**2 - (dr * pixel) ** 2) / pixel)
        result += total[np.ix_(r + dr, k + half + 1)] - total[np.ix_(r + dr, k - half)]
    return result.ravel() * pixel**2


def free_ground(shapes: Iterable[shapely.Geometry]) -> np.ndarray:
    """The ground that none of the shapes covers, in m2 for every cell of the complete grid (rows from north to south).
    It is the number of pixels of 1 m with their centre outside all of the shapes."""
    xmin, ymin, xmax, ymax = Config.AREA
    free = np.ones((ymax - ymin, xmax - xmin), np.uint8)
    pixels = rasterio.transform.from_origin(xmin, ymax, 1, 1)
    rasterio.features.rasterize(shapes, out=free, default_value=0, transform=pixels)
    columns, rows = grid_size()
    return free.reshape(rows, Config.CELL, columns, Config.CELL).sum(axis=(1, 3), dtype=int)


def mixed_use_area(group: np.ndarray) -> np.ndarray:
    """Which cells of the grid (rows from north to south) lie in a mixed-use area. Streets and other public space have
    a zoning of their own, but belong to the area around them: they follow the majority of the adjacent cells."""

    def around(grid: np.ndarray) -> np.ndarray:
        """Number of true cells in the 3 by 3 cells around every cell."""
        padded = np.pad(grid.astype(int), 1)
        rows, columns = grid.shape
        return sum(padded[r : r + rows, k : k + columns] for r in range(3) for k in range(3))

    mixed = np.isin(group, Config.MIXED_USE)
    public = np.isin(group, Config.PUBLIC_SPACE)
    count = around(mixed)
    return mixed | (public & (count > 0) & (2 * count >= around(~public)))


def _shared_measures(places: gpd.GeoDataFrame, layers: dict[str, gpd.GeoDataFrame]) -> pd.DataFrame:
    """Measures that are computed in the same way for buildings and grid cells, unrounded."""
    points = shapely.points(places["x"], places["y"])
    maximum = Config.CHILD_PLACE_DISTANCE_MAX
    result = pd.DataFrame(index=range(len(places)))
    result["school_childcare_m"] = distance_to(points, layers["schools_childcare"].geometry, maximum)
    result["play_place_m"] = distance_to(points, layers["play_places"].geometry, maximum)
    nature = layers["natura2000"].geometry.union_all()
    shapely.prepare(nature)
    result["nature"] = shapely.intersects(nature, points)
    return result


CBS_MEASURES = [("children", radius) for radius in Config.CHILD_RADII] + [("residents", Config.SURROUNDINGS_RADIUS)]


def building_measures(buildings: gpd.GeoDataFrame, layers: dict[str, gpd.GeoDataFrame]) -> pd.DataFrame:
    """The measures for the buildings, unrounded. Children and residents have a lower and an upper bound (_max)."""
    result = _shared_measures(buildings, layers).join(homes_near_buildings(buildings, layers["homes"]))
    points = shapely.points(buildings["x"], buildings["y"])
    for column, radius in CBS_MEASURES:
        low, high = cbs_around_points(layers["cbs_squares_2025"], points, radius, column)
        result[f"{column}_{radius}m"], result[f"{column}_{radius}m_max"] = low, high
    result["green_m2"] = green_around_points(layers["dense_green"], points, Config.SURROUNDINGS_RADIUS)
    return result


def cell_measures(cells: gpd.GeoDataFrame, layers: dict[str, gpd.GeoDataFrame]) -> pd.DataFrame:
    """The measures for the grid cells, unrounded."""
    number = cells["number"].to_numpy()
    result = _shared_measures(cells, layers)
    result["home_m"] = distance_to(cells.geometry.values, layers["homes"].geometry, Config.HOME_DISTANCE_MAX)
    for column, radius in CBS_MEASURES:
        low, high = cbs_around_cells(layers["cbs_squares_2025"], radius, column)
        result[f"{column}_{radius}m"], result[f"{column}_{radius}m_max"] = low[number], high[number]
    result["green_m2"] = green_around_cells(layers["dense_green"], Config.SURROUNDINGS_RADIUS)[number]
    return result
