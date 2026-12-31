# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""Places for children: schools (DUO, OpenStreetMap), child care (Landelijk Register Kinderopvang) and play places
(OpenStreetMap, BGT)."""

import io
import re
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmium
import pandas as pd
import shapely
import structlog
from shapely import wkb

from settings import Config
from webmap import pdok

logger = structlog.get_logger(__name__)


def from_osm(osm_file: Path, area: shapely.Geometry) -> gpd.GeoDataFrame:
    """Playgrounds, sports pitches and schools in OpenStreetMap, as areas and points."""
    factory = osmium.geom.WKBFactory()
    tags = osmium.filter.TagFilter(("leisure", "playground"), ("leisure", "pitch"), ("amenity", "school"))
    rows = []
    for o in osmium.FileProcessor(str(osm_file)).with_areas(tags).with_filter(tags):
        if o.is_area():
            shape = factory.create_multipolygon(o)
        elif o.is_node():
            shape = factory.create_point(o)
        else:
            continue
        kind = "school" if o.tags.get("amenity") == "school" else o.tags["leisure"]
        rows.append((kind, o.tags.get("sport", ""), o.tags.get("name", ""), wkb.loads(shape, hex=True)))
    osm = gpd.GeoDataFrame(rows, columns=["kind", "sport", "name", "geometry"], crs=Config.CRS_WGS84)
    osm = osm.to_crs(Config.CRS)
    return osm[osm.intersects(area)].reset_index(drop=True)


def play_places(osm: gpd.GeoDataFrame, green: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Playgrounds (areas, and points outside those areas), as in the report, and open fields: those in
    OpenStreetMap, and the ones in the BGT that Config.PLAY_FIELDS_BGT names."""
    is_point = osm.geom_type == "Point"
    areas = osm[(osm["kind"] == "playground") & ~is_point]
    points = osm[(osm["kind"] == "playground") & is_point]
    points = points[~points.intersects(areas.union_all())]
    sport = osm["sport"].map(lambda s: bool(set(s.split(";")) & Config.PLAY_FIELD_SPORTS))
    fields = osm[(osm["kind"] == "pitch") & ~is_point & sport & (osm.area <= Config.PLAY_FIELD_MAX)]
    bgt = green[green["local_id"].isin(Config.PLAY_FIELDS_BGT)]
    if len(bgt) != len(Config.PLAY_FIELDS_BGT):
        raise ValueError("A field in PLAY_FIELDS_BGT is no longer in the BGT")
    parts = [("playground", areas), ("playground", points), ("field", fields), ("field", bgt)]
    return pd.concat([p[["geometry"]].assign(kind=kind) for kind, p in parts], ignore_index=True)


def _table(url: str) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(pdok.fetch(url)), sep=";", dtype=str, encoding="latin-1")


def _with_point(table: pd.DataFrame, queries: Iterable[Sequence[str]]) -> gpd.GeoDataFrame:
    """The rows of a table on the point of their address. Per row a few queries, of which the first answer counts."""

    def point(attempts: Sequence[str]) -> shapely.Point | None:
        return next((p for p in map(pdok.address_point, attempts) if p is not None), None)

    with ThreadPoolExecutor(Config.PARALLEL_REQUESTS) as pool:
        points = list(pool.map(point, queries))
    gdf = gpd.GeoDataFrame(table, geometry=points, crs=Config.CRS)
    if gdf.geometry.isna().any():
        logger.warning("Without address point", name=gdf.loc[gdf.geometry.isna(), "name"].tolist())
    return gdf[gdf.geometry.notna()]


def _by_postcode(postcode: str, house_number: str) -> str:
    number = re.search(r"\d+", house_number)
    return f"postcode:{postcode.replace(' ', '')} AND huisnummer:{number[0] if number else 0}"


def _child_care() -> gpd.GeoDataFrame:
    """Day nurseries and after-school care, except in the town of Ede."""
    register = _table(Config.CHILD_CARE_REGISTER)
    municipalities = [m.lower() for m in ("Ede", *Config.NEIGHBOURS)]
    register = register[
        register["type_oko"].isin(["KDV", "BSO"])
        & (register["status"] == "Ingeschreven")
        & register["verantwoordelijke_gemeente"].str.lower().isin(municipalities)
        & (register["opvanglocatie_woonplaats"].str.lower() != "ede")
    ]
    queries = [
        [f"adresseerbaarobject_id:{bag}"] * isinstance(bag, str)
        + [_by_postcode(postcode, address.split()[-1]), f"{address} {town}"]
        for bag, postcode, address, town in zip(
            register["bag_id"],
            register["opvanglocatie_postcode"],
            register["opvanglocatie_adres"],
            register["opvanglocatie_woonplaats"],
            strict=True,
        )
    ]
    columns = {"actuele_naam_oko": "name", "type_oko": "type", "opvanglocatie_adres": "address"}
    table = register.rename(columns=columns)[[*columns.values()]]
    return _with_point(table, queries).assign(source="LRK", kind="childcare")


def _schools(osm: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Schools outside the area of the report: DUO, and the ones that only OpenStreetMap has."""
    municipalities = [m.upper() for m in ("Ede", *Config.NEIGHBOURS)]
    parts = []
    for url, kind, name in (
        (Config.PRIMARY_SCHOOLS, "PO", "INSTELLINGSNAAM"),
        (Config.SECONDARY_SCHOOLS, "VO", "VESTIGINGSNAAM"),
    ):
        duo = _table(url)
        duo = duo[duo["GEMEENTENAAM"].str.upper().isin(municipalities)]
        address = duo["STRAATNAAM"] + " " + duo["HUISNUMMER-TOEVOEGING"]
        by_postcode = map(_by_postcode, duo["POSTCODE"], duo["HUISNUMMER-TOEVOEGING"])
        queries = zip(by_postcode, address + " " + duo["PLAATSNAAM"], strict=True)
        table = pd.DataFrame({"name": duo[name], "type": kind, "address": address, "source": "DUO"})
        parts.append(_with_point(table, queries))
    duo = pd.concat(parts, ignore_index=True)
    extra = osm.loc[osm["kind"] == "school", ["name", "geometry"]].assign(type="OSM", address="", source="OSM")
    extra["geometry"] = extra.representative_point()
    extra = extra[extra.distance(duo.union_all()) > Config.SAME_SCHOOL]
    # A school can be several shapes in OpenStreetMap: only the first one counts, one with a name if there is any.
    extra = extra.sort_values("name", ascending=False)
    close = extra.geometry.apply(extra.distance).to_numpy() < Config.SAME_SCHOOL
    extra = extra[~np.tril(close, -1).any(axis=1)]
    schools = pd.concat([duo, extra], ignore_index=True).assign(kind="school")
    return schools[~schools.within(shapely.box(*Config.AREA_REPORT))]


def schools_and_child_care(
    previous: gpd.GeoDataFrame, osm: gpd.GeoDataFrame, area: shapely.Geometry
) -> gpd.GeoDataFrame:
    """The points of the report for the town of Ede, which stay as they are in the `previous` layer (`in_report`), and
    for the rest of the area the same sources and method."""
    report = previous[previous["in_report"]]
    rest = pd.concat([_schools(osm), _child_care()], ignore_index=True).assign(in_report=False)
    rest = rest.loc[rest.intersects(area), report.columns]
    logger.info("Schools and child care", report=len(report), rest=len(rest))
    return pd.concat([report, rest], ignore_index=True)
