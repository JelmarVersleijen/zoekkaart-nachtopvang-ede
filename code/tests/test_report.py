# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""The map gives the same values as the report. report.csv holds the numbers behind the report for the fourteen
locations whose building and address are the same as on the map. Left out: Next Level and Hoorn 24 (the address in the
report is not the largest in the building) and Poggenbeekstraat 30 (demolished). For the town hall the report looks at
the dwellings around one part of the building only."""

from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
import rasterio

from settings import Config
from webmap import inputs, outputs, places

REPORT = pd.read_csv(Path(__file__).parent / "report.csv").set_index("address")


@pytest.fixture(scope="module")
def buildings(result) -> pd.DataFrame:
    return result.buildings.drop_duplicates("address").set_index("address")


@pytest.mark.parametrize("measure", REPORT.columns)
def test_same_value_as_the_report(buildings, measure):
    report = REPORT[measure].dropna()
    # green_m2 is in whole m2 in the report, the other values have one decimal
    margin = 0.51 if measure == "green_m2" else 0.051
    assert (buildings.loc[report.index, measure] - report).abs().max() < margin


def test_school_or_child_care_along_the_shortest_route(buildings):
    """De Majoor: the nursery and the after-school club at 24 m. The others have none."""
    along = buildings.loc[REPORT.index, "along_route"]
    assert along[along > 0].to_dict() == {"Van Essenkwartier 2": 2}


def test_the_football_field_counts(buildings):
    assert buildings.loc["Van Essenkwartier 2", "play_place_m"] == pytest.approx(76.0, abs=0.051)


@pytest.mark.parametrize(
    ("address", "floor_area", "group", "count"),
    [("Hoofdkwartier 85 en Hoofdkwartier 86", 1693, "gemengd", 2), ("Klinkenbergerweg 4", 435, "kantoor", 1)],
)
def test_residential_buildings_on_the_longlist_take_part(buildings, address, floor_area, group, count):
    building = buildings.loc[address]
    assert (building["floor_area_m2"], building["zoning_group"]) == (floor_area, group)
    assert building["dwellings_inside"] == 0  # the location itself does not count
    # They are still homes for the other places on the map.
    numbers = building["building_id"].split(places.AND)
    assert len(numbers) == count
    assert set(numbers) <= set(inputs.read("homes")["building_id"])


def test_candidate_locations_on_the_map(result):
    """Sixteen of the 17 locations on the list lie at a building on the map: the one on Poggenbeekstraat is gone."""
    listed = result.layers["candidate_locations"]
    points = gpd.GeoSeries(gpd.points_from_xy(result.buildings["x"], result.buildings["y"]), crs=Config.CRS)
    distance = listed.geometry.map(lambda p: min(result.buildings.distance(p).min(), points.distance(p).min()))
    assert listed.loc[distance > 1, "name"].tolist() == ["Poggenbeekstraat 30"]


def test_files_for_qgis(result, tmp_path):
    outputs.write_results(result, tmp_path)
    assert len(pd.read_csv(tmp_path / "buildings.csv")) == len(gpd.read_file(tmp_path / "buildings.fgb"))
    with rasterio.open(tmp_path / "cells.tif") as tif:
        assert tif.crs == Config.CRS
        cells = result.cells.sample(300, random_state=1)
        for name in ("walk_m", "mixed_use", "children_250m"):
            image = tif.read(tif.descriptions.index(name) + 1)
            assert image[cells["row"], cells["column"]] == pytest.approx(cells[name].astype(float), rel=1e-5)
