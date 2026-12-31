# SPDX-FileCopyrightText: Contributors to the zoekkaart-nachtopvang-ede project
#
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path
from typing import ClassVar


class Config:
    """All choices behind the web map. Values that end in _REQUIRED come from the selection criteria of the municipality
    (2025 Bijlage 2 Selectiecriteria nachtopvang, November 2025). Dutch words are values as they occur in the data. "The
    report" is rapport.pdf in this repository. Its appendix B describes how everything was measured."""

    PATH_ROOT = Path(__file__).resolve().parent
    PATH_INPUTS = PATH_ROOT / "inputs"
    PATH_CACHE = PATH_ROOT / ".cache"  # downloads of `prepare`, may be deleted
    PATH_SITE = PATH_ROOT.parent  # the repository, which is the website too
    PATH_WEB = PATH_SITE / "kaart"  # the web map

    CRS = "EPSG:28992"  # RD New, also the projection of the web map
    CRS_WGS84 = "EPSG:4326"

    # Study area: the municipality. AREA is the box around it (RD New: xmin, ymin, xmax, ymax), on whole CBS squares.
    MUNICIPALITY = "0228"  # Ede
    NEIGHBOURS = ("Veenendaal", "Rhenen", "Wageningen", "Renkum", "Arnhem", "Apeldoorn", "Barneveld", "Renswoude")
    AREA = (165_900, 444_700, 193_700, 462_800)
    MARGIN = 550  # m around the municipality for which input is collected (largest distance on a slider, and a bit)
    MARGIN_NETWORK = 1_000  # m around the municipality, for walks that cross the border
    CELL = 25  # m, size of a grid cell. Has to divide 100, because of the CBS squares.

    # Walking to the day shelter. On the map it can be moved, this is where it starts.
    DAY_SHELTER = (174_265.678, 450_484.004)  # De Halte 83, PDOK Locatieserver
    SPEED_KMH = 5.0  # as in the report, the speed of openrouteservice
    MINUTES_REQUIRED = 30  # requirement 3
    MINUTES_MAX = 45  # last position of the slider before "no limit"

    # The k shortest routes with limited overlap, with the same limits as in the report
    ROUTES = 3  # k
    ROUTE_THETA = 0.5  # from 0 to 1: the part of an earlier route that an alternative may share
    ROUTE_OVERLAP_DISTANCE = 25  # m, a parallel path this close counts as shared
    ROUTE_DETOUR = 1.3  # at most 30 percent longer than the shortest route
    ROUTE_BUFFER = 50  # m, "along the walking route" as in the report

    # Buildings on the map
    FLOOR_AREA_REQUIRED = 441  # m2, requirement 6. A zone needs as much ground, which is enough for one storey.
    FLOOR_AREA_MIN = 300  # m2, start of the slider
    # A building in which all addresses have only these uses, with at least one dwelling, is a residential building and
    # does not take part. In such a building "overige gebruiksfunctie" is a garage or a storage room.
    RESIDENTIAL_USES = frozenset({"woonfunctie", "overige gebruiksfunctie"})
    # Residential buildings that do take part, because the municipality has them on its list of locations: the addresses
    # (BAG numbers) that count as one building, and the point it is measured from, as in the report.
    TAKE_PART_ANYWAY: ClassVar = {
        ("0228010000019068", "0228010000019069"): (174_829.836, 449_156.6),  # Gebouw 85/86
        ("0228010000012320",): (174_581.0, 450_509.0),  # Klinkenbergerweg 4
    }

    # Distances. Larger ones are stored as the maximum + 1 ("meer dan ... m").
    HOME_DISTANCE_REQUIRED = 10  # m, requirement 4 (in a mixed-use area 0 m)
    HOME_DISTANCE_MAX = 250
    CHILD_PLACE_DISTANCE_MAX = 500

    # Play places: playgrounds in OpenStreetMap, open fields for football, basketball or skating (larger ones belong to
    # sports clubs), and fields that OpenStreetMap lacks, as BGT begroeid terreindeel. The one below is the football
    # field opposite the Drafveld, which counts in the report too.
    PLAY_FIELD_SPORTS = frozenset({"soccer", "basketball", "multi", "skateboard"})
    PLAY_FIELD_MAX = 2_000  # m2
    PLAY_FIELDS_BGT = ("G0228.12af068c30814f288395e6285d302432",)

    CHILD_RADII = (100, 250)  # m, circles for children
    SURROUNDINGS_RADIUS = 250  # m, circle for residents and green
    CBS_SUPPRESSED_MAX = 4  # a suppressed CBS value is 0 to 4
    GREEN_PIXEL = 5  # m, resolution at which green is counted for the grid cells

    # Main groups in the zoning plans that count as a mixed-use area (gemengd gebied) for requirement 4
    MIXED_USE = ("centrum", "gemengd")
    PUBLIC_SPACE = ("verkeer", "groen", "water")

    # BAG status values, as in the report
    BUILDING_EXISTS = (
        "Pand in gebruik",
        "Pand in gebruik (niet ingemeten)",
        "Verbouwing pand",
        "Sloopvergunning verleend",
    )
    ADDRESS_IN_USE = "Verblijfsobject in gebruik"  # start of the status
    ADDRESS_RENOVATION = "Verbouwing verblijfsobject"

    # Layers of the BGT that take up the ground of a zone: streets with everything that belongs to them (footpaths,
    # parking places, verges, railways and so on), water, and buildings with other structures such as open barns
    TAKEN_GROUND = ("wegdeel", "ondersteunendwegdeel", "waterdeel", "pand", "overigbouwwerk")
    BGT_EXISTS = "bestaand"  # status, without plans

    # Green without a clear view, as in the report
    DENSE_GREEN = ("struiken", "houtwal", "loofbos", "gemengd bos", "naaldbos")
    DENSE_GREEN_PLUS = ("heesters", "bosplantsoen")

    # Light poles in the BGT. That register is not complete, so a place without one is not dark for certain.
    LIGHT_POLE = "lichtmast"
    LIGHT_RANGE = 25  # m, as in the report

    # Outlines of homes and play places on the web map, only to draw the distance to them
    OUTLINE_TOLERANCE = 0.5  # m, corners that matter less are left out
    OUTLINE_STEP = 0.5  # m, coordinates are rounded to this

    # Background map inside the web map, for use without internet. With internet the sharper tiles of PDOK lie on top.
    BACKGROUND = "https://service.pdok.nl/kadaster/brt-achtergrondkaart/wmts/v2_0/grijs/EPSG:28992/{z}/{x}/{y}.png"
    BACKGROUND_ZOOM = 9  # 6.72 m per pixel
    TILES_NORTHWEST = (-285_401.92, 903_401.92)  # corner of the tile grid in RD New
    TILES_PIXEL = 3440.64  # m per pixel on zoom level 0
    TILE = 256  # pixels

    # PDOK
    BAG = "https://api.pdok.nl/kadaster/bag/ogc/v2/collections/{layer}/items"
    BGT = "https://api.pdok.nl/lv/bgt/ogc/v1/collections/{layer}/items"
    ZONING_PLANS = "https://service.pdok.nl/kadaster/ruimtelijke-plannen/wms/v1_0"
    NATURA2000 = "https://service.pdok.nl/rvo/natura2000/wfs/v1_0"
    BOUNDARIES = "https://service.pdok.nl/kadaster/bestuurlijkegebieden/wfs/v1_0"
    ADDRESS_SEARCH = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
    CRS_URI_RD = "http://www.opengis.net/def/crs/EPSG/0/28992"
    USER_AGENT = "zoekkaart-nachtopvang-ede/1.0 (open data)"
    PARALLEL_REQUESTS = 6

    # Schools and child care outside the town of Ede. For the town itself the points of the report are used.
    CHILD_CARE_REGISTER = "https://www.landelijkregisterkinderopvang.nl/opendata/export_opendata_lrk.csv"
    PRIMARY_SCHOOLS = "https://duo.nl/open_onderwijsdata/images/01.-hoofdvestigingen-basisonderwijs.csv"
    SECONDARY_SCHOOLS = "https://duo.nl/open_onderwijsdata/images/02.-alle-vestigingen-vo.csv"
    AREA_REPORT = (170_500, 447_000, 178_500, 453_500)
    SAME_SCHOOL = 75  # m, a school in OpenStreetMap this close to one of DUO is the same school
