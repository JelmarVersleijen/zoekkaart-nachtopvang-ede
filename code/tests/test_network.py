# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

import geopandas as gpd
import pytest
from shapely import LineString, Point

from webmap.network import WalkingNetwork, is_walkable

START = Point(100, 0)


@pytest.fixture
def network() -> WalkingNetwork:
    """A block of 400 by 100 m. The start is on the south side. One school is 30 m from the east side, one far away."""
    corners = [(0, 0), (400, 0), (400, 100), (0, 100)]
    lines = [LineString([corners[i], corners[(i + 1) % 4]]) for i in range(4)]
    streets = gpd.GeoDataFrame(
        {"from_junction": [0, 1, 2, 3], "to_junction": [1, 2, 3, 0], "length_m": [line.length for line in lines]},
        geometry=lines,
    )
    return WalkingNetwork(streets, [Point(430, 50), Point(-500, 50)], buffer=50)


def walk(network: WalkingNetwork, *points: tuple[float, float]) -> tuple[list[float], list[int]]:
    metres, count = network.walk(START, network.connect([Point(p) for p in points]))
    return metres.tolist(), count.tolist()


def test_distance_with_a_straight_last_piece(network):
    # west around the block, then 20 m off the street
    assert walk(network, (50, 120)) == (pytest.approx([100 + 100 + 50 + 20]), [0])


def test_school_along_the_walk(network):
    assert walk(network, (390, 100)) == (pytest.approx([300 + 100 + 10]), [1])


def test_school_along_the_last_piece(network):
    """Halfway the east side the school is next to the last street, just before that corner it is not yet."""
    assert walk(network, (400, 40), (380, 0)) == (pytest.approx([300 + 40, 280]), [1, 0])


def test_same_street_as_the_start(network):
    assert walk(network, (160, 5), (100, 0)) == (pytest.approx([65, 0]), [0, 0])


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"highway": "footway"}, True),
        ({"highway": "cycleway"}, False),
        ({"highway": "cycleway", "foot": "yes"}, True),
        ({"highway": "residential", "sidewalk": "separate"}, False),
        ({"highway": "service", "access": "private"}, False),
        ({}, False),
    ],
)
def test_is_walkable(tags, expected):
    assert is_walkable(tags) is expected
