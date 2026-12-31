# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

import geopandas as gpd
import shapely

from settings import Config
from webmap import places


def unit(number: int, x: float, use: str, floor_area: int, status: str = "Verblijfsobject in gebruik") -> dict:
    """An address as in the BAG."""
    return {
        "identificatie": f"a{number}",
        "openbare_ruimte_naam": "Dorpsstraat",
        "huisnummer": number,
        "huisletter": None,
        "toevoeging": None,
        "gebruiksdoel": use,
        "oppervlakte": floor_area,
        "status": status,
        "geometry": shapely.Point(x, 5),
    }


def row_of_buildings(count: int) -> gpd.GeoDataFrame:
    """Buildings of 10 by 10 m, one every 20 m."""
    return gpd.GeoDataFrame(
        {"identificatie": [f"b{i}" for i in range(count)], "status": "Pand in gebruik"},
        geometry=[shapely.box(20 * i, 0, 20 * i + 10, 10) for i in range(count)],
        crs=Config.CRS,
    )


def test_which_buildings_take_part():
    units = [
        unit(1, 5, "kantoorfunctie", 500),  # takes part, with the largest address
        unit(2, 6, "winkelfunctie", 200),
        unit(3, 7, "woonfunctie", 90),
        unit(4, 25, "woonfunctie", 400),  # large house
        unit(5, 45, "woonfunctie", 1200),  # large residential building, with a garage
        unit(10, 46, "overige gebruiksfunctie", 700),
        unit(6, 65, "onderwijsfunctie", 2000),  # school
        unit(7, 85, "kantoorfunctie", 299),
        unit(8, 105, "kantoorfunctie", 900, "Verblijfsobject ingetrokken"),
        unit(9, 125, "logiesfunctie", 700, "Verbouwing verblijfsobject"),
        unit(11, 145, "overige gebruiksfunctie", 800),  # no dwellings: takes part
        unit(12, 165, "woonfunctie", 80),  # dwelling above a shop, with a garage: the shop counts
        unit(13, 166, "winkelfunctie", 350),
        unit(14, 167, "overige gebruiksfunctie", 900),
    ]
    bag_buildings = row_of_buildings(9)
    addresses = places.addresses_with_building(gpd.GeoDataFrame(units, crs=Config.CRS), bag_buildings)
    school = gpd.GeoSeries([shapely.Point(65, 5)], crs=Config.CRS)
    buildings = places.candidate_buildings(addresses, bag_buildings, school, {})
    assert buildings["address"].tolist() == ["Dorpsstraat 1", "Dorpsstraat 9", "Dorpsstraat 11", "Dorpsstraat 13"]
    assert buildings["dwellings_inside"].tolist() == [1, 0, 0, 1]
    homes = places.homes(addresses, bag_buildings).set_index("building_id")
    assert homes["dwellings"].to_dict() == {"b0": 1, "b1": 1, "b2": 1, "b8": 1}

    everywhere = shapely.box(-10, -10, 200, 20)
    assert places.selection_steps(addresses, bag_buildings, buildings, everywhere) == {
        "existing": 9,
        "with_address": 8,  # not number 8, which was withdrawn
        "not_residential": 6,  # not 4 and 5
        "large_enough": 5,  # not 7
        "no_school_or_childcare": 4,  # not 6
        "on_the_map": 4,
    }


def test_two_residential_buildings_take_part_as_one():
    units = [
        unit(1, 5, "woonfunctie", 1200),
        unit(2, 25, "woonfunctie", 1100),
        unit(3, 26, "woonfunctie", 60),  # someone else's dwelling in the second building
        unit(4, 45, "woonfunctie", 1500),  # not on the list
    ]
    bag_buildings = row_of_buildings(3)
    addresses = places.addresses_with_building(gpd.GeoDataFrame(units, crs=Config.CRS), bag_buildings)
    no_school = gpd.GeoSeries([], crs=Config.CRS)
    buildings = places.candidate_buildings(addresses, bag_buildings, no_school, {("a1", "a2"): (15.0, 5.0)})
    assert buildings.drop(columns="geometry").to_dict("records") == [
        {
            "building_id": "b0 en b1",
            "address_id": "a1 en a2",
            "address": "Dorpsstraat 1 en Dorpsstraat 2",
            "use": "woonfunctie",
            "floor_area_m2": 1200,
            "x": 15.0,
            "y": 5.0,
            "dwellings_inside": 1,
        }
    ]
    shape = shapely.MultiPolygon([shapely.box(0, 0, 10, 10), shapely.box(20, 0, 30, 10)])
    assert buildings.geometry[0].equals(shape)
