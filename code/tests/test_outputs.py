# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

import base64
import gzip
import json
import re

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from settings import Config
from webmap import inputs, outputs

MAP_DATA = json.loads(outputs.DATA_FILE.read_text(encoding="utf-8").split("window.MAP_DATA = ")[1].rstrip(";\n"))
SCRIPTS = ("unpack.js", "walking.js", "criteria.js", "areas.js", "map.js")
XMIN, YMIN = Config.AREA[:2]


def test_runs():
    assert outputs._runs(np.array([3, 4, 5, 9, 20, 21])) == [3, 3, 9, 1, 20, 2]


def with_hole() -> shapely.Polygon:
    hole = shapely.box(XMIN + 20, YMIN + 30, XMIN + 30, YMIN + 40)
    return shapely.box(XMIN + 10, YMIN + 20, XMIN + 40.5, YMIN + 50).difference(hole)


def test_rings_there_and_back():
    rings = [np.array(r).reshape(-1, 2).cumsum(axis=0) / 10 + (XMIN, YMIN) for r in outputs._rings(with_hole())]
    assert shapely.Polygon(rings[0], rings[1:]).equals_exact(with_hole(), 0.051, normalize=True)
    twins = shapely.MultiPolygon([with_hole(), shapely.box(XMIN + 60, YMIN, XMIN + 70, YMIN + 10)])
    assert len(outputs._rings(twins)) == 3


def test_outlines_there_and_back():
    """In order of reach, the hole directly after its outline and with a negative number of points."""
    shapes = gpd.GeoSeries([shapely.Point(XMIN + 5, YMIN + 5), with_hole()])
    result = outputs.outlines(shapes, np.array([75, 200]))
    assert result["points"].tolist() == [4, -4, 1]
    assert result["reach"].tolist() == [200, 200, 75]
    steps = np.column_stack((result["dx"], result["dy"])).cumsum(axis=0) * Config.OUTLINE_STEP + (XMIN, YMIN)
    assert shapely.Polygon(steps[:4], [steps[4:8]]).equals(with_hole())
    assert steps[8].tolist() == [XMIN + 5, YMIN + 5]
    assert "reach" not in outputs.outlines(shapes)


def test_pack_there_and_back():
    arrays = {"small": [0, 255], "negative": [-300, 5, 7], "large": [70_000], "decimal": [0.5, 1.25], "empty": []}
    packed = outputs.pack({k: np.array(v) for k, v in arrays.items()})
    types = [type_js for _, type_js, _ in packed["contents"]]
    assert types == ["Uint8Array", "Int16Array", "Uint32Array", "Float32Array", "Float32Array"]
    content = gzip.decompress(base64.b64decode(packed["gzip"]))
    for name, type_js, count in packed["contents"]:
        dtype = np.dtype(type_js.removesuffix("Array").lower())
        part, content = content[: count * dtype.itemsize], content[count * dtype.itemsize :]
        values = np.frombuffer(part, np.uint8).reshape(dtype.itemsize, count).T.copy().view(dtype).ravel()
        assert values.tolist() == arrays[name]
    assert not content


def test_rounding_fits_what_the_map_shows():
    measures = pd.DataFrame({k: [0.0] for k in outputs.COLUMNS} | {"green_m2": [42_559.0]})
    measures["home_m"], measures["school_childcare_m"], measures["play_place_m"] = 20.738, np.inf, 500.4
    row = outputs.rounded(measures, 1).iloc[0]
    assert (row["home_m"], row["school_childcare_m"], row["play_place_m"], row["green_ha"]) == (20.7, 501, 500, 4.3)


def test_no_addresses_or_bag_numbers_on_the_map():
    # The packed arrays only hold numbers, but short street names can appear in them by chance. The layer with the list
    # of the municipality has names, and some of those are addresses.
    text = json.dumps({k: v for k, v in MAP_DATA.items() if k not in ("arrays", "candidates")}, ensure_ascii=False)
    assert not re.search(r"0228\d{12}", text)
    streets = set(inputs.read("buildings")["address"].str.replace(r" \d+.*$", "", regex=True))
    assert len(streets) > 100
    assert not [street for street in streets if street in text]


def test_candidate_locations_without_a_verdict():
    """The 17 locations by name, with nothing but where they are."""
    candidates = MAP_DATA["candidates"]
    assert sorted(c["nr"] for c in candidates) == list(range(1, 18))
    assert [c["name"] for c in candidates] == sorted(c["name"] for c in candidates)
    assert {tuple(c) for c in candidates} == {("nr", "name", "point")}


def test_light_poles():
    """Every pole once, and only the ones that light a place in the municipality."""
    poles = inputs.read("light_poles")
    municipality = inputs.read("municipality").geometry.union_all()
    assert poles["local_id"].is_unique
    assert set(poles.geom_type) == {"Point"}
    assert poles.distance(municipality).max() <= Config.LIGHT_RANGE
    count = {name: n for name, _, n in MAP_DATA["arrays"]["contents"]}
    assert count["lightPoles.points"] == len(poles)


def test_every_array_has_a_value_per_place():
    buildings = MAP_DATA["buildings"]
    connection = ("street", "along", "straight")
    per_building = ("shape", "point", "floor_area_m2", "use", "zoning", *connection, *outputs.COLUMNS)
    assert {len(buildings[k]) for k in per_building} == {len(buildings["shape"])}
    count = {name: n for name, _, n in MAP_DATA["arrays"]["contents"]}
    per_cell = (*connection, *outputs.COLUMNS, "free_m2")
    assert {count[f"cells.{k}"] for k in per_cell} == {sum(MAP_DATA["cells"]["runs"][1::2])}


def test_single_file_is_complete(tmp_path):
    outputs.write_single_file(tmp_path)
    single = (tmp_path / outputs.SINGLE_FILE).read_text(encoding="utf-8")
    for file in (*SCRIPTS, outputs.DATA_FILE.name, "style.css"):
        line = max((Config.PATH_WEB / file).read_text(encoding="utf-8").splitlines(), key=len)
        assert line.strip()[:200] in single


def test_site_is_complete():
    """Everything the start page refers to is in the repository, and every file fits an upload through the website."""
    page = (Config.PATH_SITE / "index.html").read_text(encoding="utf-8")
    references = set(re.findall(r'(?:src|href)="(?!https?:|data:)([^"]+)"', page)) | set(
        re.findall(r'url\("(.+?)"\)', page)
    )
    assert {"kaart/index.html", "rapport.pdf", "infographic.pdf"} <= references
    assert not [name for name in references if not (Config.PATH_SITE / name).exists()]
    folders = (Config.PATH_SITE, Config.PATH_WEB, Config.PATH_INPUTS)
    assert not [f.name for folder in folders for f in folder.iterdir() if f.stat().st_size > 25 * 2**20]


def test_explanation_of_the_buildings_has_the_right_numbers():
    steps = json.loads(inputs.SOURCES.read_text(encoding="utf-8"))["selection"]
    assert steps["on_the_map"] == len(MAP_DATA["buildings"]["shape"])
    assert steps["existing"] == MAP_DATA["existingBuildings"]
    numbers = [steps[k] for k in ("existing", "with_address", "not_residential", "large_enough", "on_the_map")]
    readme = (Config.PATH_SITE / "README.md").read_text(encoding="utf-8")
    assert not [n for n in numbers if f"{n:,}".replace(",", ".") not in readme]
    assert f"({steps['large_enough'] - steps['no_school_or_childcare']})" in readme
