# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""The scripts of the web map give the same answers as Python. Skipped when Node.js is not installed."""

import json
import shutil
import subprocess
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely

from settings import Config
from webmap import measures, outputs

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")

STARTS = [Config.DAY_SHELTER, (175_100, 445_800)]  # where the day shelter is now, and a place in Bennekom
SAMPLE = 40  # buildings to look for routes to
TEXTS = {  # settings in the address bar, and what they become after reading and writing them
    "": "",
    "routeoff": "routeoff",
    "zones": "zones",
    "routeoff-zones": "zones-routeoff",
    "zones-ground550": "zones-ground550",
    "walk25-home50": "walk25-home50",
    "walknone-homenone-natureoff": "walknone-homenone-natureoff",
    "children100m20": "children100m20",
    "children500m100": "",  # a circle that the map no longer has
    "lighton-distancesoff-shelter174900x449700": "distancesoff-lighton-shelter174900x449700",
    "candidates7x3": "candidates3x7",
    "candidatesall": "candidatesall",
    "walk30-home7-nonsense": "",  # the start value, and values that do not exist
}
VIEW = (172_500, 447_800, 176_500, 452_000)  # most of the town of Ede
DISTANCES = [10, 75, 250]  # to homes


def grid(function, size: int) -> dict:
    """A grid with the value of a function of the distance to its middle, and nothing on the edge."""
    along = np.arange(size) - size // 2
    values = function(np.hypot(*np.meshgrid(along, along)))
    values[[0, -1]] = values[:, [0, -1]] = np.nan
    return {"values": [None if np.isnan(v) else v for v in values.ravel().tolist()], "columns": size}


CONTOURS = [
    {**grid(lambda distance: distance, 25), "limit": 7.3},  # a circle
    {**grid(lambda distance: abs(distance - 6), 25), "limit": 2.5},  # a ring
    {**grid(lambda distance: distance, 9), "limit": 100},  # everything, up to the edge
]


@pytest.fixture(scope="module")
def report() -> pd.Series:
    """Per address the lengths of the routes in the report."""
    return pd.read_csv(Path(__file__).parent / "report_routes.csv").groupby("address")["length_m"].agg(list)


@pytest.fixture(scope="module")
def routes_to(result, report) -> list[int]:
    """The buildings to look for routes to: a sample, and the ones in the report."""
    near = np.flatnonzero(result.buildings["walk_m"] <= Config.MINUTES_MAX * Config.SPEED_KMH * 1000 / 60)
    sample = np.random.default_rng(1).choice(near, SAMPLE, replace=False)
    address = result.buildings.reset_index().drop_duplicates("address").set_index("address")["index"]
    return [*sample.tolist(), *address[report.index].tolist()]


@pytest.fixture(scope="module")
def browser(tmp_path_factory, routes_to) -> dict:
    questions = {
        "starts": STARTS,
        "routesTo": routes_to,
        "columns": [*outputs.COLUMNS, "free_m2"],
        "texts": list(TEXTS),
        "view": [v - Config.AREA[i % 2] for i, v in enumerate(VIEW)],
        "distances": DISTANCES,
        "contours": CONTOURS,
    }
    file = tmp_path_factory.mktemp("browser") / "questions.json"
    file.write_text(json.dumps(questions))
    script = Path(__file__).parent / "browser.js"
    answers = subprocess.run([NODE, script, Config.PATH_WEB, file], capture_output=True, check=True)
    return json.loads(answers.stdout)


@pytest.mark.parametrize("nr", range(len(STARTS)))
def test_same_walk_as_python(result, browser, nr):
    start, answer = shapely.Point(STARTS[nr]), browser["perStart"][nr]
    for kind, connections, margin in (
        ("buildings", result.building_connections, 0.6),  # whole metres, with streets drawn in decimetres
        ("cells", result.cell_connections, 1.6),  # for cells both parts of the last piece are in whole metres too
    ):
        metres, count = result.network.walk(start, connections)
        assert np.abs(answer[kind]["walk_m"] - metres).max() < margin
        # Two walks of the same length can pass different schools.
        assert (answer[kind]["along_route"] != count).mean() < 0.001


def test_unpack(result, browser):
    values = outputs.rounded(result.cells, 0).assign(free_m2=result.cells["free_m2"])
    sums = browser["perStart"][0]["cells"]["values"]
    assert sums == {k: pytest.approx(values[k].sum()) for k in values}


def test_routes_stay_within_the_limits(result, browser, routes_to):
    """The first route is the shortest one. The others are at most 30% longer and share at most half with another."""
    schools = shapely.STRtree(result.layers["schools_childcare"].geometry.values)
    counts = []
    for nr, routes in zip(routes_to, browser["perStart"][0]["routes"], strict=True):
        lines = [shapely.LineString(route["line"]) for route in routes]
        shortest = result.buildings["walk_m"][nr]
        assert routes[0]["metres"] == pytest.approx(shortest, abs=0.2)
        assert all(route["metres"] <= shortest * Config.ROUTE_DETOUR + 0.2 for route in routes)
        for line, route in zip(lines, routes, strict=True):
            # Streets are drawn in the national grid, but measured over the globe.
            assert route["metres"] == pytest.approx(line.length, rel=0.003, abs=0.2)
            assert route["along"] == len(schools.query(line, "dwithin", distance=Config.ROUTE_BUFFER))
        for i, line in enumerate(lines):
            for earlier in lines[:i]:
                shared = line.intersection(earlier.buffer(Config.ROUTE_OVERLAP_DISTANCE)).length / earlier.length
                assert shared < Config.ROUTE_THETA + 0.05
        counts.append(len(routes))
    assert max(counts) == Config.ROUTES


def test_same_routes_as_the_report(browser, report):
    """report_routes.csv holds the routes to the day shelter in the report, for the locations in test_report.py."""
    answer = browser["perStart"][0]
    routes = answer["routes"][-len(report) :]
    assert [len(r) for r in routes] == [len(lengths) for lengths in report]
    for own, lengths in zip(routes, report, strict=True):
        assert [route["metres"] for route in own] == pytest.approx(lengths, abs=0.3)
    # And the same number of schools and nurseries within 50 m of any route.
    along = dict(zip(report.index, answer["alongAny"][-len(report) :], strict=True))
    assert {address: count for address, count in along.items() if count} == {
        "Stationsweg 109": 2,
        "Van Essenkwartier 2": 2,
        "Hoofdkwartier 85 en Hoofdkwartier 86": 2,
    }


@pytest.mark.parametrize("nr", range(len(STARTS)))
def test_quick_answer_for_schools_along_the_routes(browser, nr):
    answer = browser["perStart"][nr]
    assert answer["alongAnyQuick"] == answer["alongAny"]
    assert 0 < np.count_nonzero(answer["alongAny"]) < len(answer["alongAny"])


def test_settings_in_the_address_bar(browser):
    assert [answer["text"] for answer in browser["settings"]] == list(TEXTS.values())


@pytest.mark.parametrize(
    ("kind", "start", "no_routes"), [("buildings", "", "routeoff"), ("cells", "zones", "zones-routeoff")]
)
def test_places_that_meet_the_requirements_of_the_municipality(result, browser, kind, start, no_routes):
    """The map opens with buildings. The visitor can switch to zones, which need free ground instead of floor area."""
    places, walks = getattr(result, kind), browser["perStart"][0][kind]
    values = outputs.rounded(places, 1 if kind == "buildings" else 0)
    meets = (
        (np.array(walks["walk_m"]) <= Config.MINUTES_REQUIRED * Config.SPEED_KMH * 1000 / 60)
        & ((values["mixed_use"] == 1) | (values["home_m"] >= Config.HOME_DISTANCE_REQUIRED))
        & (values["nature"] == 0)
    )
    meets &= places["floor_area_m2" if kind == "buildings" else "free_m2"] >= Config.FLOOR_AREA_REQUIRED
    # As long as the other routes are not known, the map counts the schools along the shortest one.
    without_school = np.array(walks["along_route"]) == 0
    count = {answer["text"]: answer["count"] for answer in browser["settings"]}
    assert count[start] == (meets & without_school).sum()
    assert count[no_routes] == meets.sum()
    assert 0 < (meets & without_school).sum() < meets.sum()


@pytest.mark.parametrize("nr", range(len(DISTANCES)))
def test_drawn_distance_to_homes(result, browser, nr):
    """What the map covers is the ground within that distance of a home, also when it leaves out most of the homes."""
    distance, drawn = DISTANCES[nr], browser["drawn"][nr]
    assert drawn["width"] == 2 * distance
    x0, y0, x1, y1 = VIEW
    points = shapely.points(np.random.default_rng(1).uniform((x0, y0), (x1, y1), (3000, 2)))
    exact = measures.distance_to(points, result.layers["homes"].geometry, Config.HOME_DISTANCE_MAX)

    # Every home is drawn as a line around it and as a whole, without its courtyard.
    rings = [np.array(line) + Config.AREA[:2] for line in drawn["lines"]]
    lines = gpd.GeoSeries([shapely.LineString([*r, r[0]]) if len(r) > 2 else shapely.Point(r[0]) for r in rings])
    near = measures.distance_to(points, lines, distance) <= distance
    shapes = np.array([shapely.Polygon(r) if len(r) > 2 else shapely.Polygon() for r in rings], dtype=object)
    inside = np.bincount(shapely.STRtree(shapes).query(points, predicate="within")[0], minlength=len(points)) % 2 == 1
    # The cells that are too close as a whole, see map.js
    home_m = outputs.rounded(result.cells, 0)["home_m"]
    cells = result.cells.geometry.values[home_m + np.sqrt(2) * Config.CELL < distance]
    filled = np.isin(np.arange(len(points)), shapely.STRtree(cells).query(points, predicate="within")[0])

    clear = np.abs(exact - distance) > 1  # outlines are simplified, so close to the edge it can differ
    assert ((near | inside | filled) == (exact <= distance))[clear].all()
    assert 0.1 < (exact <= distance).mean() < 0.99


def test_contour(browser):
    circle, ring, everything = browser["contours"]
    middle = CONTOURS[0]["columns"] // 2
    radii = [[np.hypot(x - middle, y - middle) for x, y in line] for line in (*circle, *ring)]
    assert len(circle) == 1 and len(ring) == 2 and len(everything) == 1
    assert radii[0] == pytest.approx([7.3] * len(radii[0]), abs=0.05)
    assert sorted(np.mean(line) for line in radii[1:]) == pytest.approx([3.5, 8.5], abs=0.05)
    for line in (*circle, *ring, *everything):  # closed, without jumps
        steps = np.diff([*line, line[0]], axis=0)
        assert np.hypot(*steps.T).max() <= np.sqrt(2)
    assert np.ptp(everything[0], axis=0).tolist() == [7, 7]  # halfway to the empty cells on the edge
