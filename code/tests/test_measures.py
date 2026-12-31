# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

import geopandas as gpd
import numpy as np
import pytest
import shapely

from settings import Config
from webmap import inputs, measures, places


@pytest.fixture(scope="module")
def sample() -> gpd.GeoDataFrame:
    """Cells in and around the town of Ede, where most measures are not zero."""
    cells = places.grid_cells(inputs.read("municipality").geometry.union_all())
    return cells[cells.within(shapely.box(*Config.AREA_REPORT))].sample(200, random_state=1)


@pytest.mark.parametrize(("column", "radius"), measures.CBS_MEASURES)
def test_cbs_around_cells_equals_cbs_around_points(sample, column, radius):
    squares = inputs.read("cbs_squares_2025")
    points = shapely.points(sample["x"], sample["y"])
    direct = measures.cbs_around_points(squares, points, radius, column)
    for grid, total in zip(measures.cbs_around_cells(squares, radius, column), direct, strict=True):
        assert total.max() > 0
        assert grid[sample["number"]] == pytest.approx(total, abs=1e-6)


def test_green_around_cells_is_close_to_green_around_points(sample):
    green = inputs.read("dense_green")
    direct = measures.green_around_points(green, shapely.points(sample["x"], sample["y"]), 250)
    difference = measures.green_around_cells(green, 250)[sample["number"]] - direct
    # Pixels of 5 m against exact shapes: less than 1 percent of the circle
    assert np.abs(difference).max() < 0.01 * np.pi * 250**2


def test_overlapping_green_counts_once():
    green = gpd.GeoDataFrame(
        geometry=[shapely.box(0, 0, 10, 10), shapely.box(5, 0, 15, 10), shapely.box(500, 0, 510, 10)]
    )
    around = measures.green_around_points(green, shapely.points([(0, 0), (900, 0)]), 100)
    assert around.tolist() == pytest.approx([150, 0])


def test_homes_near_buildings_from_facade_to_facade():
    house = shapely.box(20, 0, 30, 10)
    flat = shapely.box(0, 60, 10, 70)
    homes = gpd.GeoDataFrame({"building_id": ["house", "flat"], "dwellings": [1, 12]}, geometry=[house, flat])
    buildings = gpd.GeoDataFrame(
        {"building_id": ["empty", "flat"], "dwellings_inside": [0, 11]}, geometry=[shapely.box(0, 0, 10, 10), flat]
    )
    near = measures.homes_near_buildings(buildings, homes)
    assert near["facade_m"].tolist() == pytest.approx([10, np.hypot(10, 50)])
    assert near["home_m"].tolist() == [10, 0]  # other dwellings in the building itself: distance 0
    assert near[["dwellings_25m", "dwellings_50m", "dwellings_100m"]].values.tolist() == [[1, 13, 13], [0, 0, 1]]


def test_own_homes_of_two_buildings_that_take_part_as_one():
    shapes = [shapely.box(x, 0, x + 10, 10) for x in (0, 30, 70)]
    homes = gpd.GeoDataFrame({"building_id": ["a", "b", ""], "dwellings": [1, 1, 1]}, geometry=shapes)
    building = gpd.GeoDataFrame(
        {"building_id": [f"a{places.AND}b"], "dwellings_inside": [0]}, geometry=[shapely.MultiPolygon(shapes[:2])]
    )
    assert measures.homes_near_buildings(building, homes).loc[0].tolist() == [30, 30, 0, 1, 1]


def test_free_ground():
    """Overlapping shapes count once, and a shape counts in every cell it covers a part of."""
    xmin, _, _, ymax = Config.AREA
    street = shapely.box(xmin, ymax - 10, xmin + 35, ymax)  # 10 m wide, through the first cell and into the second
    house = shapely.box(xmin + 5, ymax - 15, xmin + 15, ymax - 5)  # half of it on the street
    free = measures.free_ground([street, house])
    columns, rows = places.grid_size()
    assert free.shape == (rows, columns)
    assert free[0, :3].tolist() == [625 - 250 - 50, 625 - 100, 625]
    assert (free[1:] == 625).all()


def test_free_ground_is_known_for_every_cell(result):
    assert result.cells["free_m2"].between(0, Config.CELL**2).all()


def test_street_follows_the_area_around_it():
    group = np.array([["centrum", "verkeer", "centrum"], ["centrum", "verkeer", "wonen"], ["wonen"] * 3])
    assert measures.mixed_use_area(group).tolist() == [[True, True, True], [True, False, False], [False] * 3]
