# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

"""Search map for a night shelter in Ede. Python computes what does not change, the browser computes the walks and
compares.

uv run python main.py                    calculate and fill the web map, with the files in inputs/ (no internet needed)
uv run python main.py --export FOLDER    also write the map as a single file, and all values for QGIS
uv run python main.py prepare OSM CBS    fill inputs/ again from PDOK and two files, see README.md
"""

from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
import typer

from settings import Config
from webmap import inputs, measures, outputs, places
from webmap.network import Connections, WalkingNetwork

LAYERS = ("municipality", "homes", "cbs_squares_2025", "schools_childcare", "play_places", "dense_green", "natura2000")
LAYERS += ("walking_network", "candidate_locations", "light_poles")
app = typer.Typer(add_completion=False)


@dataclass(frozen=True)
class Result:
    """Buildings and grid cells with all measures (unrounded), how they are connected to the streets, and the input."""

    buildings: gpd.GeoDataFrame
    cells: gpd.GeoDataFrame
    building_connections: Connections
    cell_connections: Connections
    network: WalkingNetwork
    layers: dict[str, gpd.GeoDataFrame]


def compute() -> Result:
    layers = {layer: inputs.read(layer) for layer in LAYERS}
    network = WalkingNetwork(layers["walking_network"], layers["schools_childcare"].geometry.values)

    buildings = inputs.read("buildings")
    buildings = buildings.join(measures.building_measures(buildings, layers))
    buildings["zoning_group"] = inputs.zoning_groups("building", buildings["building_id"])
    buildings["mixed_use"] = buildings["zoning_group"].isin(Config.MIXED_USE)

    cells = places.grid_cells(layers["municipality"].geometry.union_all())
    cells = cells.join(measures.cell_measures(cells, layers))
    cells["free_m2"] = inputs.free_ground(cells["number"])
    columns, rows = places.grid_size()
    group = np.full(rows * columns, "", dtype="U40")
    group[cells["number"]] = inputs.zoning_groups("cell", places.cell_name(cells))
    cells["mixed_use"] = measures.mixed_use_area(group.reshape(rows, columns)).ravel()[cells["number"]]

    # From the current day shelter. The web map does this again when the shelter is moved.
    start = shapely.Point(Config.DAY_SHELTER)
    connections = [network.connect(shapely.points(place["x"], place["y"])) for place in (buildings, cells)]
    for place, connection in zip((buildings, cells), connections, strict=True):
        place["walk_m"], place["along_route"] = network.walk(start, connection)
    return Result(buildings, cells, *connections, network, layers)


@app.callback(invoke_without_command=True)
def calculate(
    ctx: typer.Context,
    export: Path | None = typer.Option(None, help="Also write the map as a single file and all values for QGIS here."),
) -> None:
    """Calculate and fill the web map with the files in inputs/."""
    if ctx.invoked_subcommand:
        return
    sources = inputs.check()
    result = compute()
    outputs.write_data(outputs.map_data(result, sources))
    if export:
        outputs.write_single_file(export)
        outputs.write_results(result, export / "results")


@app.command()
def prepare(osm_file: Path, cbs_file: Path) -> None:
    """Fill inputs/ again from PDOK, an extract of OpenStreetMap (.osm.pbf) and the CBS squares of 100 m (.gpkg)."""
    inputs.prepare(osm_file, cbs_file)


if __name__ == "__main__":
    app()
