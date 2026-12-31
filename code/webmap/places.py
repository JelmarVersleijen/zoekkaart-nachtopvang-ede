# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""The places on the map: buildings that are large enough, and grid cells."""

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from settings import Config

AND = " en "  # between the numbers and addresses of buildings that take part as one


def addresses_with_building(units: gpd.GeoDataFrame, bag_buildings: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Every address (BAG verblijfsobject) with the existing building (BAG pand) it lies in."""
    status = units["status"].astype(str)
    in_use = status.str.startswith(Config.ADDRESS_IN_USE)
    units = units[in_use | (status == Config.ADDRESS_RENOVATION)]
    addresses = gpd.GeoDataFrame(
        {
            "address_id": units["identificatie"],
            "address": _address(units),
            "use": units["gebruiksdoel"].astype(str),
            "floor_area_m2": units["oppervlakte"].astype(int),
            "in_use": in_use[units.index],
        },
        geometry=units.geometry,
        crs=units.crs,
    )
    existing = bag_buildings.loc[bag_buildings["status"].isin(Config.BUILDING_EXISTS), ["identificatie", "geometry"]]
    existing = existing.rename(columns={"identificatie": "building_id"})
    pairs = gpd.sjoin(addresses, existing, how="left", predicate="within")
    pairs = pairs.sort_values(["address_id", "building_id"]).drop_duplicates("address_id").drop(columns="index_right")
    # As in the report: a dwelling is an address in use with (among others) a residential function.
    pairs["dwelling"] = pairs["in_use"] & pairs["use"].str.contains("woonfunctie")
    return pairs.reset_index(drop=True)


def _address(units: gpd.GeoDataFrame) -> pd.Series:
    suffix = units["toevoeging"].map(lambda t: f"-{t}" if isinstance(t, str) and t else "")
    letter = units["huisletter"].map(lambda t: t if isinstance(t, str) else "")
    number = units["huisnummer"].astype(int).astype(str)
    return units["openbare_ruimte_naam"].astype(str) + " " + number + letter + suffix


def homes(addresses: gpd.GeoDataFrame, bag_buildings: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Buildings with at least one dwelling, and how many. A dwelling outside every building keeps its address point."""
    dwellings = addresses[addresses["dwelling"]]
    shapes = bag_buildings.drop_duplicates("identificatie").set_index("identificatie").geometry
    count = dwellings.dropna(subset="building_id").groupby("building_id").size()
    inside = gpd.GeoDataFrame(
        {"building_id": count.index, "dwellings": count.values}, geometry=shapes[count.index].values
    )
    loose = dwellings[dwellings["building_id"].isna()]
    loose = gpd.GeoDataFrame({"building_id": "", "dwellings": 1}, index=loose.index, geometry=loose.geometry)
    return gpd.GeoDataFrame(pd.concat([inside, loose], ignore_index=True), crs=Config.CRS)


def takes_part(addresses: gpd.GeoDataFrame) -> pd.Series:
    """The addresses that can put their building on the map: every address in a building, except dwellings. An address
    with a residential and another use is no dwelling here. In a building with a dwelling, an address with only
    "overige gebruiksfunctie" is a garage or a storage room of the dwellings, so it does not count either."""
    residential = addresses["use"].str.contains("woonfunctie")
    with_dwelling = addresses["building_id"].isin(addresses.loc[residential, "building_id"])
    part_of_home = with_dwelling & addresses["use"].map(lambda use: set(use.split(",")) <= Config.RESIDENTIAL_USES)
    return addresses["building_id"].notna() & ~part_of_home


def candidate_buildings(
    addresses: gpd.GeoDataFrame,
    bag_buildings: gpd.GeoDataFrame,
    child_places: gpd.GeoSeries,
    take_part_anyway: dict[tuple[str, ...], tuple[float, float]],
) -> gpd.GeoDataFrame:
    """Buildings that take part: the largest address that is no dwelling (see `takes_part`) has at least FLOOR_AREA_MIN,
    and there is no school or child care in the building now. The address point (x, y) stands for the building in every
    distance and circle, as in the report. `take_part_anyway` lists the exceptions, as in
    Config.TAKE_PART_ANYWAY."""
    largest = addresses[takes_part(addresses) & (addresses["floor_area_m2"] >= Config.FLOOR_AREA_MIN)]
    largest = largest.sort_values(["floor_area_m2", "address_id"], ascending=[False, True])
    largest = largest.drop_duplicates("building_id").sort_values("building_id").reset_index(drop=True)

    shapes = bag_buildings.drop_duplicates("identificatie").set_index("identificatie").geometry
    shape = shapes[largest["building_id"]]
    with_children = np.unique(shapely.STRtree(shape.values).query(child_places.values, predicate="intersects")[1])
    dwellings = addresses[addresses["dwelling"]].groupby("building_id")["address_id"].agg(set)
    result = gpd.GeoDataFrame(
        {
            **{k: largest[k] for k in ("building_id", "address_id", "address", "use", "floor_area_m2")},
            "x": largest.geometry.x,
            "y": largest.geometry.y,
            # The address itself does not count as a dwelling in the building.
            "dwellings_inside": [
                len(dwellings.get(building, set()) - {address})
                for building, address in zip(largest["building_id"], largest["address_id"], strict=True)
            ],
        },
        geometry=shape.values,
        crs=Config.CRS,
    )
    extra = [_as_one(addresses, shapes, numbers, point) for numbers, point in take_part_anyway.items()]
    return gpd.GeoDataFrame(pd.concat([result.drop(index=with_children), *extra], ignore_index=True), crs=Config.CRS)


def selection_steps(
    addresses: gpd.GeoDataFrame,
    bag_buildings: gpd.GeoDataFrame,
    buildings: gpd.GeoDataFrame,
    municipality: shapely.Geometry,
) -> dict[str, int]:
    """How many buildings (BAG panden) in the municipality are left after every step of `candidate_buildings`."""
    shapely.prepare(municipality)
    existing = bag_buildings[bag_buildings["status"].isin(Config.BUILDING_EXISTS)].drop_duplicates("identificatie")
    points = existing.geometry.representative_point()
    inside = addresses[shapely.intersects(municipality, addresses.geometry.values)]
    no_dwelling = inside[takes_part(inside)]
    large_enough = no_dwelling.loc[no_dwelling["floor_area_m2"] >= Config.FLOOR_AREA_MIN, "building_id"].unique()
    return {
        "existing": int(shapely.intersects(municipality, points.values).sum()),
        "with_address": inside["building_id"].nunique(),
        "not_residential": no_dwelling["building_id"].nunique(),
        "large_enough": len(large_enough),
        "no_school_or_childcare": int(buildings["building_id"].isin(large_enough).sum()),
        "on_the_map": len(buildings),  # with the exceptions in Config.TAKE_PART_ANYWAY
    }


def _as_one(
    addresses: gpd.GeoDataFrame, shapes: gpd.GeoSeries, numbers: tuple[str, ...], point: tuple[float, float]
) -> gpd.GeoDataFrame:
    """The buildings of these addresses as one row of `candidate_buildings`, with the values of the largest address."""
    own = addresses.set_index("address_id").loc[list(numbers)]
    others = addresses["building_id"].isin(own["building_id"]) & ~addresses["address_id"].isin(numbers)
    largest = own.loc[own["floor_area_m2"].idxmax()]
    return gpd.GeoDataFrame(
        {
            "building_id": [AND.join(own["building_id"])],
            "address_id": [AND.join(numbers)],
            "address": [AND.join(own["address"])],
            "use": [largest["use"]],
            "floor_area_m2": [largest["floor_area_m2"]],
            "x": [point[0]],
            "y": [point[1]],
            "dwellings_inside": [int((others & addresses["dwelling"]).sum())],
        },
        geometry=[shapely.union_all(shapes[own["building_id"]].values)],
        crs=Config.CRS,
    )


def grid_size() -> tuple[int, int]:
    """Number of columns and rows of the grid over the box around the municipality."""
    xmin, ymin, xmax, ymax = Config.AREA
    if any(v % 100 for v in Config.AREA) or 100 % Config.CELL:
        raise ValueError("The grid has to fit the CBS squares of 100 m")
    return (xmax - xmin) // Config.CELL, (ymax - ymin) // Config.CELL


def grid_cells(municipality: shapely.Geometry) -> gpd.GeoDataFrame:
    """Grid cells with their centre in the municipality, row by row from the north-west corner. `number` is the position
    of the cell in the complete grid."""
    xmin, _, _, ymax = Config.AREA
    columns, rows = grid_size()
    x = xmin + (np.arange(columns) + 0.5) * Config.CELL
    y = ymax - (np.arange(rows) + 0.5) * Config.CELL
    shapely.prepare(municipality)
    number = np.flatnonzero(shapely.contains_xy(municipality, *np.meshgrid(x, y)))
    row, column = np.divmod(number, columns)
    x, y, half = x[column], y[row], Config.CELL / 2
    shape = shapely.box(x - half, y - half, x + half, y + half)
    return gpd.GeoDataFrame(
        {"number": number, "column": column, "row": row, "x": x, "y": y}, geometry=shape, crs=Config.CRS
    )


def cell_name(cells: gpd.GeoDataFrame) -> pd.Series:
    return cells["column"].astype(str) + "-" + cells["row"].astype(str)
