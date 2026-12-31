# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""Walking distance over the streets of OpenStreetMap from the day shelter to any number of places at once.

Same network and same distances as in the report: a place is connected to the nearest point on the nearest street, and
the straight distance to that point is added. One search gives the distance to every junction, and each place reads its
distance from both ends of its street. The web map does the same in walking.js, so that the day shelter can be moved
there.
"""

import heapq
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import quoteattr

import geopandas as gpd
import networkx as nx
import numpy as np
import osmium
import osmnx as ox
import shapely
import structlog
from shapely.ops import substring

from settings import Config

logger = structlog.get_logger(__name__)

ox.settings.useful_tags_way = [
    *ox.settings.useful_tags_way,
    "foot",
    "sidewalk",
    "sidewalk:both",
    "sidewalk:left",
    "sidewalk:right",
]

# The exclusions of osmnx' network_type="walk" filter (osmnx 2.x), applied to a local file instead of Overpass.
WALK_EXCLUDE_HIGHWAY = {
    "abandoned",
    "bus_guideway",
    "busway",
    "construction",
    "cycleway",
    "motor",
    "motorway",
    "motorway_link",
    "no",
    "planned",
    "platform",
    "proposed",
    "raceway",
    "razed",
    "rest_area",
    "services",
}
WALK_EXCLUDE_UNLESS_FOOT = {"cycleway", "busway"}
WALK_FOOT_ALLOWED = {"yes", "designated", "permissive"}


def is_walkable(data: dict) -> bool:
    """osmnx' walk filter with a Dutch addition: cycle paths and bus lanes count when OSM explicitly allows walking."""

    def tag(key: str) -> str:
        value = data.get(key, "")
        return ";".join(value) if isinstance(value, list) else str(value)

    highway, foot = tag("highway"), tag("foot")
    if not highway:
        return False
    for h in highway.split(";"):
        if h in WALK_EXCLUDE_HIGHWAY and not (h in WALK_EXCLUDE_UNLESS_FOOT and foot in WALK_FOOT_ALLOWED):
            return False
    if tag("area") == "yes" or tag("access") == "private" or foot == "no" or tag("service") == "private":
        return False
    # Roads whose sidewalks are mapped as separate ways: the road itself is excluded, the sidewalk is walkable.
    return not any(tag(k) == "separate" for k in ("sidewalk", "sidewalk:both", "sidewalk:left", "sidewalk:right"))


def _extract(osm_file: Path, area: shapely.Geometry, target: Path) -> None:
    """All ways with a highway tag that touch an area, complete, as OSM XML for osmnx."""
    border = gpd.GeoSeries([area], crs=Config.CRS).to_crs(Config.CRS_WGS84).iloc[0]
    west, south, east, north = border.bounds
    ways = (
        osmium.FileProcessor(str(osm_file))
        .with_locations()
        .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
        .with_filter(osmium.filter.KeyFilter("highway"))
    )
    points: dict[int, tuple[float, float]] = {}
    chosen: dict[int, tuple[list[int], dict[str, str]]] = {}
    for way in ways:
        own = {n.ref: (n.lon, n.lat) for n in way.nodes if n.location.valid()}
        if any(west <= lon <= east and south <= lat <= north for lon, lat in own.values()):
            chosen[way.id] = ([n.ref for n in way.nodes if n.ref in own], dict(way.tags))
            points |= own
    inside = shapely.contains_xy(border, *np.array(list(points.values())).T)
    inside = set(np.fromiter(points, int)[inside].tolist())
    chosen = {nr: way for nr, way in chosen.items() if not inside.isdisjoint(way[0])}
    needed = {ref for refs, _ in chosen.values() for ref in refs}
    with target.open("w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<osm version="0.6">\n')
        f.writelines(
            f'<node id="{ref}" lat="{points[ref][1]:.7f}" lon="{points[ref][0]:.7f}"/>\n' for ref in sorted(needed)
        )
        for nr, (refs, tags) in sorted(chosen.items()):
            f.write(f'<way id="{nr}">')
            f.writelines(f'<nd ref="{ref}"/>' for ref in refs)
            f.writelines(f"<tag k={quoteattr(k)} v={quoteattr(v)}/>" for k, v in sorted(tags.items()))
            f.write("</way>\n")
        f.write("</osm>\n")
    logger.info("Streets from OpenStreetMap", ways=len(chosen), points=len(needed))


def walk_graph(osm_xml: Path) -> nx.MultiGraph:
    """Largest connected walking network in RD New. Junctions are nodes; every street between two junctions is one edge,
    with its line in `geometry`, running from node `from` to node `to`."""
    graph = ox.graph_from_xml(osm_xml, bidirectional=True, simplify=False, retain_all=True)
    graph.remove_edges_from([(u, v, k) for u, v, k, d in graph.edges(keys=True, data=True) if not is_walkable(d)])
    graph.remove_nodes_from(list(nx.isolates(graph)))
    graph = ox.truncate.largest_component(graph, strongly=False)
    graph = ox.simplify_graph(graph)
    graph = ox.project_graph(graph, to_crs=Config.CRS)
    graph = ox.convert.to_undirected(graph)
    logger.info("Walking network", junctions=len(graph), streets=graph.number_of_edges())
    return graph


def streets_from_osm(osm_file: Path, area: shapely.Geometry) -> gpd.GeoDataFrame:
    """The walking network as one row per street: numbers of the junctions at both ends, length and line."""
    with tempfile.TemporaryDirectory() as folder:
        xml = Path(folder) / "streets.osm"
        _extract(osm_file, area, xml)
        graph = walk_graph(xml)
    streets = gpd.GeoDataFrame(
        [(d["from"], d["to"], d["length"], d["geometry"]) for _, _, d in graph.edges(data=True)],
        columns=["from_junction", "to_junction", "length_m", "geometry"],
        crs=Config.CRS,
    )
    # Streets that lie close together get numbers close together. That keeps the file of the web map small.
    streets = streets.iloc[streets.hilbert_distance().argsort(kind="stable")].reset_index(drop=True)
    ends = ["from_junction", "to_junction"]
    number = {node: i for i, node in enumerate(dict.fromkeys(streets[ends].to_numpy().ravel()))}
    return streets.assign(**{end: streets[end].map(number) for end in ends})


@dataclass(frozen=True)
class Connections:
    """How places are connected to the network."""

    street: np.ndarray  # number of the nearest street
    along: np.ndarray  # m from the first end of that street to the point closest to the place
    straight: np.ndarray  # m in a straight line from that point to the place
    # Schools and child care along that straight line, along the street from its first end to the point, and along the
    # street from its second end to the point, as bits. Only for the places that have any.
    pieces: dict[int, tuple[int, int, int]]


class WalkingNetwork:
    """The walking network.

    `passed` (optional) are places along the way, such as schools. For every walk the network keeps which of them lie
    within `buffer` metres of it, as the bits of a number.
    """

    def __init__(
        self,
        streets: gpd.GeoDataFrame,
        passed: Sequence[shapely.Geometry] = (),
        buffer: float = Config.ROUTE_BUFFER,
    ):
        self.first, self.second = streets["from_junction"].to_numpy(), streets["to_junction"].to_numpy()
        self.length = streets["length_m"].to_numpy(float)
        self.line = np.asarray(streets.geometry.values, dtype=object)
        self.tree = shapely.STRtree(self.line)
        self.passed_tree = shapely.STRtree(np.asarray(passed, dtype=object))
        self.buffer = buffer
        self.street_bits = self.bits(self.line)
        self.neighbours: list[list[tuple[int, int]]] = [[] for _ in range(max(self.first.max(), self.second.max()) + 1)]
        for i, (first, second) in enumerate(zip(self.first.tolist(), self.second.tolist(), strict=True)):
            self.neighbours[first].append((second, i))
            self.neighbours[second].append((first, i))

    def bits(self, lines: Sequence[shapely.Geometry]) -> dict[int, int]:
        """The places within the buffer of each line, for the lines that have any."""
        result: dict[int, int] = {}
        for i, j in zip(*self.passed_tree.query(lines, predicate="dwithin", distance=self.buffer), strict=True):
            result[int(i)] = result.get(int(i), 0) | 1 << int(j)
        return result

    def _piece(self, street: int, start: float, end: float) -> int:
        """The places along a part of a street, between two distances from its first end."""
        if street not in self.street_bits:
            return 0
        limits = (v / self.length[street] for v in (start, end))
        return self.bits([substring(self.line[street], *limits, normalized=True)]).get(0, 0)

    def connect(self, points: Sequence[shapely.Point]) -> Connections:
        """Connect places to the nearest point on the nearest street."""
        points = np.asarray(points, dtype=object)
        street = self.tree.nearest(points)
        part = shapely.line_locate_point(self.line[street], points, normalized=True)
        on_street = shapely.line_interpolate_point(self.line[street], part, normalized=True)
        along = part * self.length[street]
        lines = np.stack([shapely.get_coordinates(on_street), shapely.get_coordinates(points)], axis=1)
        straight = self.bits(shapely.linestrings(lines))
        pieces = {}
        for i in sorted({*straight, *np.flatnonzero(np.isin(street, list(self.street_bits))).tolist()}):
            s = int(street[i])
            piece = (straight.get(i, 0), self._piece(s, 0, along[i]), self._piece(s, along[i], self.length[s]))
            if any(piece):
                pieces[i] = piece
        return Connections(street, along, shapely.distance(points, on_street), pieces)

    def _search(self, start: Connections) -> tuple[np.ndarray, list[int]]:
        """Dijkstra from the start to every junction: the distance, and the places along the walk as bits."""
        s, along, straight = int(start.street[0]), float(start.along[0]), float(start.straight[0])
        bits_straight, bits_first, bits_second = start.pieces.get(0, (0, 0, 0))
        distance, walk = np.full(len(self.neighbours), np.inf), [0] * len(self.neighbours)
        done = [False] * len(self.neighbours)
        queue = [
            (straight + along, int(self.first[s]), bits_straight | bits_first),
            (straight + self.length[s] - along, int(self.second[s]), bits_straight | bits_second),
        ]
        heapq.heapify(queue)
        length = self.length.tolist()
        while queue:
            metres, junction, bits = heapq.heappop(queue)
            if done[junction]:
                continue
            done[junction], distance[junction], walk[junction] = True, metres, bits
            for neighbour, i in self.neighbours[junction]:
                if not done[neighbour]:
                    heapq.heappush(queue, (metres + length[i], neighbour, bits | self.street_bits.get(i, 0)))
        return distance, walk

    def walk(self, start: shapely.Point, places: Connections) -> tuple[np.ndarray, np.ndarray]:
        """Walking distance (m) from the start to every place, and the number of schools along each walk."""
        origin = self.connect([start])
        distance, walk = self._search(origin)
        first, second = self.first[places.street], self.second[places.street]
        via_first = distance[first] + places.along
        via_second = distance[second] + self.length[places.street] - places.along
        metres = np.minimum(via_first, via_second)
        end = (via_first > via_second).astype(int)  # the end of the street where the walk arrives: 0 or 1
        junction = np.where(end, second, first)
        count = np.array([bits.bit_count() for bits in walk])[junction]
        for i, piece in places.pieces.items():
            count[i] = (walk[junction[i]] | piece[0] | piece[1 + end[i]]).bit_count()

        # In the street of the start itself there is no junction in between.
        s, start_along = int(origin.street[0]), float(origin.along[0])
        direct = origin.straight[0] + np.abs(places.along - start_along)
        for i in np.flatnonzero((places.street == s) & (direct < metres)):
            metres[i] = direct[i]
            between = self._piece(s, *sorted((start_along, float(places.along[i]))))
            none = (0, 0, 0)
            count[i] = (origin.pieces.get(0, none)[0] | between | places.pieces.get(int(i), none)[0]).bit_count()
        return metres + places.straight, count
