"""
Resort/location resolver.

Maps a free-text resort name to a ResortLocation (lat/lon + state).

Resolution order:
  1. Exact or fuzzy match against the hardcoded RESORTS table (fast, offline)
  2. Nominatim geocoding fallback for unknown locations

The "sc_id" field in each _RESORTS entry is the SnoCountry numeric resort ID.
These are populated by running:
    python scripts/fetch_resort_list.py
after obtaining a SnoCountry API key. Resorts without a known sc_id will
fall back to Open-Meteo for all data.

Usage:
    from snowbot.snow.resolver import SnowResolver
    loc = SnowResolver().resolve("Vail")        # → ResortLocation
    loc = SnowResolver().resolve("Park City")   # → ResortLocation
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from snowbot.snow.models import ResortLocation
from snowbot.log_util import describe

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# SNOTEL coverage quality thresholds
# ---------------------------------------------------------------------------

SNOTEL_GOOD_MI     = 5.0    # Station is essentially on-mountain
SNOTEL_MARGINAL_MI = 15.0   # Neighboring basin — same general snowpack

# Quality icons shown in menus and posts
SNOTEL_ICON_GOOD     = "❄"   # Observed snow data (on-mountain station)
SNOTEL_ICON_MARGINAL = "≈"   # Nearby station — approximate
SNOTEL_ICON_NONE     = "○"   # Model estimate only


def snotel_quality(dist_mi: Optional[float], triplet: Optional[str]) -> str:
    """Return 'good', 'marginal', or 'none' based on station distance."""
    if triplet is None or dist_mi is None:
        return "none"
    if dist_mi <= SNOTEL_GOOD_MI:
        return "good"
    if dist_mi <= SNOTEL_MARGINAL_MI:
        return "marginal"
    return "none"


def snotel_icon(dist_mi: Optional[float], triplet: Optional[str]) -> str:
    """Return the display icon for the SNOTEL quality tier."""
    q = snotel_quality(dist_mi, triplet)
    return {
        "good":     SNOTEL_ICON_GOOD,
        "marginal": SNOTEL_ICON_MARGINAL,
        "none":     SNOTEL_ICON_NONE,
    }[q]


# ---------------------------------------------------------------------------
# Hardcoded resort table — name aliases, coords, state, elevation, SnoCountry ID
#
# Fields:
#   sc_id         — SnoCountry numeric resort ID (None = Open-Meteo only)
#   snotel        — NRCS AWDB station triplet (None = no nearby SNTL station)
#   snotel_dist_mi — Distance in miles from resort to SNOTEL station
#   postal_code   — ZIP/postal code for the resort area
# ---------------------------------------------------------------------------

_RESORTS: list[dict] = [
    # -------------------------------------------------------------------------
    # Colorado
    # -------------------------------------------------------------------------
    {"names": ["vail", "vail ski resort", "vail mountain"],
     "display": "Vail", "lat": 39.6400, "lon": -106.3742, "state": "CO", "elev": 3527,
     "postal_code": "81657", "sc_id": 303023,
     "snotel": "842:CO:SNTL", "snotel_dist_mi": 1.6},    # Vail Mountain
    {"names": ["breckenridge", "breck", "breckenridge ski resort"],
     "display": "Breckenridge", "lat": 39.4817, "lon": -106.0384, "state": "CO", "elev": 3914,
     "postal_code": "80424", "sc_id": 303007,
     "snotel": "415:CO:SNTL", "snotel_dist_mi": 7.1},    # Copper Mountain (nearest)
    {"names": ["aspen", "aspen mountain"],
     "display": "Aspen Mountain", "lat": 39.1911, "lon": -106.8175, "state": "CO", "elev": 3651,
     "postal_code": "81611", "sc_id": 303003,
     "snotel": "1101:CO:SNTL", "snotel_dist_mi": 11.2},  # Chapman Tunnel
    {"names": ["snowmass", "aspen snowmass", "snowmass village"],
     "display": "Snowmass", "lat": 39.2084, "lon": -106.9497, "state": "CO", "elev": 3650,
     "postal_code": "81615", "sc_id": 303020,
     "snotel": "669:CO:SNTL", "snotel_dist_mi": 13.8},   # North Lost Trail
    {"names": ["beaver creek", "beaver creek resort"],
     "display": "Beaver Creek", "lat": 39.6042, "lon": -106.5167, "state": "CO", "elev": 3488,
     "postal_code": "81620", "sc_id": 303005,
     "snotel": "1041:CO:SNTL", "snotel_dist_mi": 0.5},   # Beaver Ck Village
    {"names": ["telluride", "telluride ski resort"],
     "display": "Telluride", "lat": 37.9375, "lon": -107.8123, "state": "CO", "elev": 3832,
     "postal_code": "81435", "sc_id": 303022,
     "snotel": "1344:CO:SNTL", "snotel_dist_mi": 3.8},   # Alta Lakes
    {"names": ["steamboat", "steamboat springs", "steamboat ski resort"],
     "display": "Steamboat Springs", "lat": 40.4850, "lon": -106.8317, "state": "CO", "elev": 3221,
     "postal_code": "80487", "sc_id": 303021,
     "snotel": "457:CO:SNTL", "snotel_dist_mi": 4.3},    # Dry Lake
    {"names": ["copper", "copper mountain", "copper mountain resort"],
     "display": "Copper Mountain", "lat": 39.5014, "lon": -106.1516, "state": "CO", "elev": 3750,
     "postal_code": "80443", "sc_id": 303009,
     "snotel": "415:CO:SNTL", "snotel_dist_mi": 1.4},    # Copper Mountain
    {"names": ["arapahoe basin", "a-basin", "abasin"],
     "display": "Arapahoe Basin", "lat": 39.6423, "lon": -105.8717, "state": "CO", "elev": 3979,
     "postal_code": "80435", "sc_id": 303001,
     "snotel": "505:CO:SNTL", "snotel_dist_mi": 0.3},    # Grizzly Peak
    {"names": ["keystone", "keystone resort", "keystone ski"],
     "display": "Keystone", "lat": 39.5792, "lon": -105.9347, "state": "CO", "elev": 3658,
     "postal_code": "80435", "sc_id": 303014,
     "snotel": "505:CO:SNTL", "snotel_dist_mi": 5.8},    # Grizzly Peak
    {"names": ["crested butte", "crested butte mountain resort"],
     "display": "Crested Butte", "lat": 38.8697, "lon": -106.9878, "state": "CO", "elev": 3707,
     "postal_code": "81224", "sc_id": 303010,
     "snotel": "380:CO:SNTL", "snotel_dist_mi": 2.5},    # Butte
    {"names": ["eldora", "eldora mountain resort"],
     "display": "Eldora", "lat": 39.9486, "lon": -105.5639, "state": "CO", "elev": 3252,
     "postal_code": "80466", "sc_id": 303011,
     "snotel": "564:CO:SNTL", "snotel_dist_mi": 1.6},    # Lake Eldora
    {"names": ["loveland", "loveland ski area"],
     "display": "Loveland", "lat": 39.6814, "lon": -105.9016, "state": "CO", "elev": 4080,
     "postal_code": "80444", "sc_id": 303015,
     "snotel": "602:CO:SNTL", "snotel_dist_mi": 0.5},    # Loveland Basin
    {"names": ["winter park", "winter park resort"],
     "display": "Winter Park", "lat": 39.8917, "lon": -105.7631, "state": "CO", "elev": 2903,
     "postal_code": "80482", "sc_id": 303024,
     "snotel": "1186:CO:SNTL", "snotel_dist_mi": 5.8},   # Fool Creek
    {"names": ["wolf creek", "wolf creek ski area"],
     "display": "Wolf Creek", "lat": 37.4827, "lon": -106.8021, "state": "CO", "elev": 3353,
     "postal_code": "81154", "sc_id": 303025,
     "snotel": "874:CO:SNTL", "snotel_dist_mi": 0.3},    # Wolf Creek Summit
    # -------------------------------------------------------------------------
    # Utah
    # -------------------------------------------------------------------------
    {"names": ["park city", "park city mountain", "park city resort", "pcmr"],
     "display": "Park City Mountain", "lat": 40.6514, "lon": -111.5079, "state": "UT", "elev": 3051,
     "postal_code": "84060", "sc_id": None,
     "snotel": "814:UT:SNTL", "snotel_dist_mi": 2.3},    # Thaynes Canyon
    {"names": ["snowbird", "snowbird resort", "snowbird ski"],
     "display": "Snowbird", "lat": 40.5830, "lon": -111.6550, "state": "UT", "elev": 3353,
     "postal_code": "84092", "sc_id": None,
     "snotel": "766:UT:SNTL", "snotel_dist_mi": 1.0},    # Snowbird
    {"names": ["alta", "alta ski area", "alta utah"],
     "display": "Alta", "lat": 40.5882, "lon": -111.6385, "state": "UT", "elev": 2601,
     "postal_code": "84092", "sc_id": None,
     "snotel": "1308:UT:SNTL", "snotel_dist_mi": 0.2},   # Atwater
    {"names": ["deer valley", "deer valley resort"],
     "display": "Deer Valley", "lat": 40.6374, "lon": -111.4964, "state": "UT", "elev": 2917,
     "postal_code": "84060", "sc_id": None,
     "snotel": "814:UT:SNTL", "snotel_dist_mi": 2.2},    # Thaynes Canyon
    {"names": ["canyons", "the canyons", "canyons resort"],
     "display": "Canyons Village", "lat": 40.6818, "lon": -111.5615, "state": "UT", "elev": 2088,
     "postal_code": "84098", "sc_id": None,
     "snotel": "856:UT:SNTL", "snotel_dist_mi": 2.7},    # Parleys Upper
    {"names": ["solitude", "solitude mountain resort"],
     "display": "Solitude Mountain", "lat": 40.6199, "lon": -111.5919, "state": "UT", "elev": 3158,
     "postal_code": "84121", "sc_id": None,
     "snotel": "366:UT:SNTL", "snotel_dist_mi": 1.5},    # Brighton
    # -------------------------------------------------------------------------
    # California
    # -------------------------------------------------------------------------
    {"names": ["mammoth", "mammoth mountain", "mammoth ski"],
     "display": "Mammoth Mountain", "lat": 37.6308, "lon": -119.0326, "state": "CA", "elev": 3369,
     "postal_code": "93546", "sc_id": None,
     "snotel": "MHP:CA:MSNT", "snotel_dist_mi": 1.4},    # Mammoth Pass (MSNT network)
    {"names": ["palisades tahoe", "squaw valley", "squaw", "palisades"],
     "display": "Palisades Tahoe", "lat": 39.1969, "lon": -120.2358, "state": "CA", "elev": 2335,
     "postal_code": "96146", "sc_id": 916011,
     "snotel": "784:CA:SNTL", "snotel_dist_mi": 1.7},    # Palisades Tahoe
    {"names": ["northstar", "northstar california", "northstar tahoe"],
     "display": "Northstar California", "lat": 39.2741, "lon": -120.1212, "state": "CA", "elev": 2399,
     "postal_code": "96161", "sc_id": None,
     "snotel": "834:CA:SNTL", "snotel_dist_mi": 3.8},    # Truckee #2
    {"names": ["heavenly", "heavenly mountain resort", "heavenly tahoe"],
     "display": "Heavenly Mountain", "lat": 38.9352, "lon": -119.9400, "state": "CA", "elev": 3064,
     "postal_code": "96150", "sc_id": None,
     "snotel": "518:CA:SNTL", "snotel_dist_mi": 1.5},    # Heavenly Valley
    {"names": ["kirkwood", "kirkwood mountain resort"],
     "display": "Kirkwood", "lat": 38.6845, "lon": -120.0660, "state": "CA", "elev": 2377,
     "postal_code": "95646", "sc_id": None,
     "snotel": "1067:CA:SNTL", "snotel_dist_mi": 3.5},   # Carson Pass
    # -------------------------------------------------------------------------
    # Wyoming
    # -------------------------------------------------------------------------
    {"names": ["jackson hole", "jackson", "jhmr", "jackson hole mountain resort"],
     "display": "Jackson Hole Mountain Resort", "lat": 43.5876, "lon": -110.8277, "state": "WY", "elev": 1924,
     "postal_code": "83025", "sc_id": None,
     "snotel": "689:WY:SNTL", "snotel_dist_mi": 6.5},    # Phillips Bench
    # -------------------------------------------------------------------------
    # Montana
    # -------------------------------------------------------------------------
    {"names": ["big sky", "big sky resort", "big sky montana"],
     "display": "Big Sky Resort", "lat": 45.2599, "lon": -111.4008, "state": "MT", "elev": 2286,
     "postal_code": "59716", "sc_id": None,
     "snotel": "590:MT:SNTL", "snotel_dist_mi": 1.6},    # Lone Mountain
    # -------------------------------------------------------------------------
    # Idaho
    # -------------------------------------------------------------------------
    {"names": ["sun valley", "sun valley resort"],
     "display": "Sun Valley", "lat": 43.6960, "lon": -114.3513, "state": "ID", "elev": 2780,
     "postal_code": "83353", "sc_id": None,
     "snotel": "895:ID:SNTL", "snotel_dist_mi": 6.0},    # Chocolate Gulch
    # -------------------------------------------------------------------------
    # New Mexico
    # -------------------------------------------------------------------------
    {"names": ["taos", "taos ski valley"],
     "display": "Taos Ski Valley", "lat": 36.5953, "lon": -105.4411, "state": "NM", "elev": 3159,
     "postal_code": "87525", "sc_id": None,
     "snotel": "1168:NM:SNTL", "snotel_dist_mi": 1.2},   # Taos Powderhorn
    # -------------------------------------------------------------------------
    # Vermont — no SNTL stations; Open-Meteo only
    # -------------------------------------------------------------------------
    {"names": ["stowe", "stowe mountain resort", "stowe vermont"],
     "display": "Stowe Mountain Resort", "lat": 44.5243, "lon": -72.7813, "state": "VT", "elev": 1339,
     "postal_code": "05672", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["killington", "killington resort", "killington vermont"],
     "display": "Killington Resort", "lat": 43.6045, "lon": -72.8201, "state": "VT", "elev": 1293,
     "postal_code": "05751", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["sugarbush", "sugarbush resort"],
     "display": "Sugarbush Resort", "lat": 44.1373, "lon": -72.9054, "state": "VT", "elev": 1201,
     "postal_code": "05674", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # -------------------------------------------------------------------------
    # US Midwest (MN, WI, MI) — no SNTL stations; Open-Meteo only.
    # Coordinates from OpenStreetMap ski-area features; elev = USGS 3DEP at that point.
    # -------------------------------------------------------------------------
    # Minnesota
    {"names": ["afton alps", "afton alps ski"],
     "display": "Afton Alps", "lat": 44.8545, "lon": -92.7907, "state": "MN", "elev": 282,
     "postal_code": "55001", "sc_id": 612002, "snotel": None, "snotel_dist_mi": None},
    {"names": ["lutsen", "lutsen mountains"],
     "display": "Lutsen Mountains", "lat": 47.6560, "lon": -90.7251, "state": "MN", "elev": 378,
     "postal_code": "55612", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["spirit mountain", "spirit mtn"],
     "display": "Spirit Mountain", "lat": 46.7176, "lon": -92.2124, "state": "MN", "elev": 287,
     "postal_code": "55810", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["buck hill"],
     "display": "Buck Hill", "lat": 44.7233, "lon": -93.2856, "state": "MN", "elev": 333,
     "postal_code": "55306", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["giants ridge"],
     "display": "Giants Ridge", "lat": 47.5714, "lon": -92.3140, "state": "MN", "elev": 536,
     "postal_code": "55708", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["wild mountain"],
     "display": "Wild Mountain", "lat": 45.4888, "lon": -92.7053, "state": "MN", "elev": 237,
     "postal_code": "55084", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["hyland hills", "hyland"],
     "display": "Hyland Hills", "lat": 44.8435, "lon": -93.3644, "state": "MN", "elev": 266,
     "postal_code": "55438", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Wisconsin
    {"names": ["granite peak", "granite peak wausau"],
     "display": "Granite Peak", "lat": 44.9287, "lon": -89.6827, "state": "WI", "elev": 381,
     "postal_code": "54401", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["cascade mountain"],
     "display": "Cascade Mountain", "lat": 43.4999, "lon": -89.5147, "state": "WI", "elev": 310,
     "postal_code": "53901", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["wilmot", "wilmot mountain"],
     "display": "Wilmot Mountain", "lat": 42.4998, "lon": -88.1904, "state": "WI", "elev": 251,
     "postal_code": "53192", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["mt la crosse", "mt. la crosse", "mount la crosse", "mt lacrosse", "mt. lacrosse",
               "mount lacrosse", "la crosse ski", "lacrosse ski"],
     "display": "Mt. La Crosse", "lat": 43.7437, "lon": -91.1830, "state": "WI", "elev": 228,
     "postal_code": "54601", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["devils head", "devil's head"],
     "display": "Devil's Head", "lat": 43.4217, "lon": -89.6278, "state": "WI", "elev": 358,
     "postal_code": "53561", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["whitecap", "whitecap mountains"],
     "display": "Whitecap Mountains", "lat": 46.4079, "lon": -90.3957, "state": "WI", "elev": 447,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["trollhaugen"],
     "display": "Trollhaugen", "lat": 45.3496, "lon": -92.6202, "state": "WI", "elev": 327,
     "postal_code": "54009", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Michigan
    {"names": ["boyne mountain", "boyne"],
     "display": "Boyne Mountain", "lat": 45.1652, "lon": -84.9392, "state": "MI", "elev": 261,
     "postal_code": "49713", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["the highlands", "boyne highlands", "highlands harbor springs"],
     "display": "The Highlands", "lat": 45.4770, "lon": -84.9454, "state": "MI", "elev": 363,
     "postal_code": "49740", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["crystal mountain michigan", "crystal mountain mi"],
     "display": "Crystal Mountain", "lat": 44.5193, "lon": -85.9907, "state": "MI", "elev": 243,
     "postal_code": "49683", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["nubs nob", "nub's nob"],
     "display": "Nub's Nob", "lat": 45.4668, "lon": -84.9019, "state": "MI", "elev": 390,
     "postal_code": "49740", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["mount bohemia", "mt bohemia", "bohemia"],
     "display": "Mount Bohemia", "lat": 47.3911, "lon": -88.0097, "state": "MI", "elev": 383,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["big powderhorn", "big powderhorn mountain", "powderhorn"],
     "display": "Big Powderhorn", "lat": 46.5041, "lon": -90.0960, "state": "MI", "elev": 494,
     "postal_code": "49911", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["caberfae", "caberfae peaks"],
     "display": "Caberfae Peaks", "lat": 44.2424, "lon": -85.7174, "state": "MI", "elev": 414,
     "postal_code": "49601", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["pine knob"],
     "display": "Pine Knob", "lat": 42.7447, "lon": -83.3679, "state": "MI", "elev": 344,
     "postal_code": "48348", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # -------------------------------------------------------------------------
    # -------------------------------------------------------------------------
    # Oregon
    # -------------------------------------------------------------------------
    {"names": ["mt bachelor", "mount bachelor", "bachelor"],
     "display": "Mt. Bachelor", "lat": 43.9743, "lon": -121.6864, "state": "OR", "elev": 2195,
     "postal_code": "97702", "sc_id": None,
     "snotel": "815:OR:SNTL", "snotel_dist_mi": 12.0},  # Three Creeks Meadow
    # -------------------------------------------------------------------------
    # Washington
    # -------------------------------------------------------------------------
    {"names": ["crystal mountain", "crystal mountain washington"],
     "display": "Crystal Mountain", "lat": 46.9354, "lon": -121.4748, "state": "WA", "elev": 1341,
     "postal_code": "98022", "sc_id": None,
     "snotel": "642:WA:SNTL", "snotel_dist_mi": 2.1},  # Morse Lake
    {"names": ["stevens pass"],
     "display": "Stevens Pass", "lat": 47.7462, "lon": -121.0859, "state": "WA", "elev": 1238,
     "postal_code": "98826", "sc_id": None,
     "snotel": "791:WA:SNTL", "snotel_dist_mi": 0.3},  # Stevens Pass
    {"names": ["mt baker", "mount baker", "baker"],
     "display": "Mt. Baker", "lat": 48.8550, "lon": -121.6730, "state": "WA", "elev": 1067,
     "postal_code": "98244", "sc_id": None,
     "snotel": "909:WA:SNTL", "snotel_dist_mi": 5.4},  # Wells Creek
    # -------------------------------------------------------------------------
    # Alaska
    # -------------------------------------------------------------------------
    {"names": ["alyeska", "alyeska resort"],
     "display": "Alyeska Resort", "lat": 60.9586, "lon": -149.1107, "state": "AK", "elev": 250,
     "postal_code": "99587", "sc_id": None,
     "snotel": "1103:AK:SNTL", "snotel_dist_mi": 0.7},  # Mt. Alyeska
    # -------------------------------------------------------------------------
    # Nevada
    # -------------------------------------------------------------------------
    {"names": ["mt rose", "mount rose", "mt rose ski tahoe"],
     "display": "Mt. Rose", "lat": 39.3144, "lon": -119.8903, "state": "NV", "elev": 2638,
     "postal_code": "89511", "sc_id": None,
     "snotel": "652:NV:SNTL", "snotel_dist_mi": 0.3},  # Mt Rose Ski Area
    # -------------------------------------------------------------------------
    # Utah additions
    # -------------------------------------------------------------------------
    {"names": ["brighton", "brighton resort", "brighton utah"],
     "display": "Brighton Resort", "lat": 40.5986, "lon": -111.5831, "state": "UT", "elev": 2667,
     "postal_code": "84121", "sc_id": None,
     "snotel": "366:UT:SNTL", "snotel_dist_mi": 0.1},  # Brighton
    {"names": ["snowbasin", "snowbasin resort"],
     "display": "Snowbasin Resort", "lat": 41.2119, "lon": -111.8519, "state": "UT", "elev": 1924,
     "postal_code": "84317", "sc_id": None,
     "snotel": "333:UT:SNTL", "snotel_dist_mi": 12.3},  # Ben Lomond Trail
    # -------------------------------------------------------------------------
    # Wyoming addition
    # -------------------------------------------------------------------------
    {"names": ["grand targhee", "grand targhee resort"],
     "display": "Grand Targhee Resort", "lat": 43.7888, "lon": -110.9577, "state": "WY", "elev": 2392,
     "postal_code": "83414", "sc_id": None,
     "snotel": "1082:WY:SNTL", "snotel_dist_mi": 1.6},  # Grand Targhee
    # -------------------------------------------------------------------------
    # Montana addition
    # -------------------------------------------------------------------------
    {"names": ["whitefish", "whitefish mountain", "whitefish mountain resort"],
     "display": "Whitefish Mountain Resort", "lat": 48.4799, "lon": -114.3558, "state": "MT", "elev": 2152,
     "postal_code": "59937", "sc_id": None,
     "snotel": "1311:MT:SNTL", "snotel_dist_mi": 19.7},  # Stryker Basin (marginal — 19.7mi)
    # -------------------------------------------------------------------------
    # Maine
    # -------------------------------------------------------------------------
    {"names": ["sunday river", "sunday river resort"],
     "display": "Sunday River", "lat": 44.4683, "lon": -70.8567, "state": "ME", "elev": 744,
     "postal_code": "04261", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["sugarloaf", "sugarloaf mountain", "sugarloaf resort"],
     "display": "Sugarloaf", "lat": 45.0316, "lon": -70.3151, "state": "ME", "elev": 1291,
     "postal_code": "04947", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # -------------------------------------------------------------------------
    # New Hampshire
    # -------------------------------------------------------------------------
    {"names": ["loon mountain", "loon mountain resort"],
     "display": "Loon Mountain", "lat": 44.0312, "lon": -71.6236, "state": "NH", "elev": 966,
     "postal_code": "03251", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["cannon mountain", "cannon"],
     "display": "Cannon Mountain", "lat": 44.1562, "lon": -71.7028, "state": "NH", "elev": 1262,
     "postal_code": "03580", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # -------------------------------------------------------------------------
    # Vermont addition
    # -------------------------------------------------------------------------
    {"names": ["jay peak", "jay peak resort"],
     "display": "Jay Peak", "lat": 44.9259, "lon": -72.5213, "state": "VT", "elev": 1272,
     "postal_code": "05859", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # =========================================================================
    # Canada — Open-Meteo only (non-SNOTEL regions)
    # =========================================================================
    # British Columbia
    {"names": ["whistler", "whistler blackcomb", "whistler bc"],
     "display": "Whistler Blackcomb", "lat": 50.1150, "lon": -122.9500, "state": "BC", "country": "CA", "elev": 1100,
     "postal_code": "V0N 0A0", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["revelstoke", "revelstoke mountain resort"],
     "display": "Revelstoke Mountain Resort", "lat": 50.9583, "lon": -118.1638, "state": "BC", "country": "CA", "elev": 511,
     "postal_code": "V0E 2S0", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["big white", "big white ski resort"],
     "display": "Big White Ski Resort", "lat": 49.7216, "lon": -118.9266, "state": "BC", "country": "CA", "elev": 1755,
     "postal_code": "V1P 1P3", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["sun peaks", "sun peaks resort"],
     "display": "Sun Peaks Resort", "lat": 50.8746, "lon": -119.9256, "state": "BC", "country": "CA", "elev": 1255,
     "postal_code": "V0E 5N0", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["fernie", "fernie alpine resort"],
     "display": "Fernie Alpine Resort", "lat": 49.4639, "lon": -115.0866, "state": "BC", "country": "CA", "elev": 1052,
     "postal_code": "V0B 1M6", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["kicking horse", "kicking horse mountain resort"],
     "display": "Kicking Horse Mountain Resort", "lat": 51.2976, "lon": -117.0483, "state": "BC", "country": "CA", "elev": 1190,
     "postal_code": "V0A 1H0", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["red mountain", "red mountain resort"],
     "display": "Red Mountain Resort", "lat": 49.1017, "lon": -117.8188, "state": "BC", "country": "CA", "elev": 1161,
     "postal_code": "V0G 1Y0", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["panorama", "panorama mountain resort"],
     "display": "Panorama Mountain Resort", "lat": 50.4603, "lon": -116.2403, "state": "BC", "country": "CA", "elev": 1150,
     "postal_code": "V0A 1T0", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Alberta
    {"names": ["lake louise", "lake louise ski", "lake louise ski resort"],
     "display": "Lake Louise Ski Resort", "lat": 51.4419, "lon": -116.1622, "state": "AB", "country": "CA", "elev": 1645,
     "postal_code": "T0L 1E0", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["banff sunshine", "sunshine village", "banff sunshine village"],
     "display": "Banff Sunshine Village", "lat": 51.1150, "lon": -115.7641, "state": "AB", "country": "CA", "elev": 1660,
     "postal_code": "T1L 1J5", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["marmot basin", "marmot basin jasper"],
     "display": "Marmot Basin", "lat": 52.8011, "lon": -118.0832, "state": "AB", "country": "CA", "elev": 1698,
     "postal_code": "T0E 1E0", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Québec
    {"names": ["mont-tremblant", "tremblant"],
     "display": "Mont-Tremblant", "lat": 46.1167, "lon": -74.5999, "state": "QC", "country": "CA", "elev": 211,
     "postal_code": "J8E 1T1", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # =========================================================================
    # Japan — Open-Meteo only
    # =========================================================================
    # Hokkaido
    {"names": ["niseko", "niseko grand hirafu", "niseko hirafu"],
     "display": "Niseko Grand Hirafu", "lat": 42.8635, "lon": 140.6981, "state": "HK", "country": "JP", "elev": 613,
     "postal_code": "044-0080", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["rusutsu", "rusutsu resort"],
     "display": "Rusutsu Resort", "lat": 42.7500, "lon": 140.9000, "state": "HK", "country": "JP", "elev": 715,
     "postal_code": "048-1503", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["furano", "furano ski resort"],
     "display": "Furano Ski Resort", "lat": 43.3427, "lon": 142.3840, "state": "HK", "country": "JP", "elev": 659,
     "postal_code": "076-8511", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["kiroro", "kiroro mountain resort"],
     "display": "Kiroro Mountain Resort", "lat": 43.0701, "lon": 140.9891, "state": "HK", "country": "JP", "elev": 850,
     "postal_code": "046-0571", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Nagano
    {"names": ["hakuba", "happo-one", "hakuba valley", "hakuba happo-one"],
     "display": "Hakuba Valley (Happo-One)", "lat": 36.7201, "lon": 137.8525, "state": "NG", "country": "JP", "elev": 900,
     "postal_code": "399-9301", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["nozawa onsen", "nozawa"],
     "display": "Nozawa Onsen", "lat": 36.9100, "lon": 138.3900, "state": "NG", "country": "JP", "elev": 823,
     "postal_code": "389-2502", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["shiga kogen", "shiga"],
     "display": "Shiga Kogen", "lat": 36.7057, "lon": 138.5079, "state": "NG", "country": "JP", "elev": 1300,
     "postal_code": "381-0401", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Niigata
    {"names": ["naeba", "naeba ski resort"],
     "display": "Naeba Ski Resort", "lat": 36.7896, "lon": 138.7837, "state": "NI", "country": "JP", "elev": 933,
     "postal_code": "949-6292", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # =========================================================================
    # Japan, added Dec 2026 — Open-Meteo only. Coordinates from OpenStreetMap;
    # elev is the terrain height at that point (what the forecast is for)
    {"names": ["sapporo teine", "teine"],
     "display": "Sapporo Teine", "lat": 43.0844, "lon": 141.2051, "state": "HK", "country": "JP", "elev": 548,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["sapporo kokusai", "kokusai"],
     "display": "Sapporo Kokusai", "lat": 43.0730, "lon": 141.0702, "state": "HK", "country": "JP", "elev": 849,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["tomamu", "hoshino resorts tomamu"],
     "display": "Hoshino Resorts Tomamu", "lat": 43.0702, "lon": 142.6114, "state": "HK", "country": "JP", "elev": 729,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["asahidake", "daisetsuzan asahidake"],
     "display": "Asahidake", "lat": 43.6574, "lon": 142.8118, "state": "HK", "country": "JP", "elev": 1285,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["zao onsen", "zao"],
     "display": "Zao Onsen", "lat": 38.1641, "lon": 140.3955, "state": "YM", "country": "JP", "elev": 853,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["hakkoda", "hakkoda ropeway"],
     "display": "Hakkoda", "lat": 40.6784, "lon": 140.8453, "state": "AO", "country": "JP", "elev": 898,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["appi kogen", "appi"],
     "display": "Appi Kogen", "lat": 39.9872, "lon": 140.9583, "state": "IW", "country": "JP", "elev": 914,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["geto kogen", "geto"],
     "display": "Geto Kogen", "lat": 39.2360, "lon": 140.9058, "state": "IW", "country": "JP", "elev": 641,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["nekoma mountain", "nekoma", "hoshino resorts nekoma", "alts bandai", "alts"],
     "display": "Nekoma Mountain (Alts Bandai)", "lat": 37.5951, "lon": 140.0325, "state": "FK", "country": "JP", "elev": 938,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["myoko akakura", "akakura", "akakura onsen", "myoko"],
     "display": "Myoko Akakura Onsen", "lat": 36.8964, "lon": 138.1674, "state": "NI", "country": "JP", "elev": 893,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["lotte arai", "arai resort"],
     "display": "Lotte Arai", "lat": 36.9909, "lon": 138.1816, "state": "NI", "country": "JP", "elev": 332,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["gala yuzawa", "yuzawa"],
     "display": "GALA Yuzawa", "lat": 36.9503, "lon": 138.7996, "state": "NI", "country": "JP", "elev": 362,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["hakuba cortina", "cortina hakuba"],
     "display": "Hakuba Cortina", "lat": 36.7788, "lon": 137.8825, "state": "NG", "country": "JP", "elev": 959,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["madarao kogen", "madarao"],
     "display": "Madarao Kogen", "lat": 36.8483, "lon": 138.2799, "state": "NG", "country": "JP", "elev": 1015,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["tenjindaira", "tanigawadake", "minakami"],
     "display": "Tenjindaira (Minakami)", "lat": 36.8250, "lon": 138.9550, "state": "GM", "country": "JP", "elev": 973,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},

    # -------------------------------------------------------------------------
    # Europe — Open-Meteo only
    # =========================================================================
    # France
    {"names": ["chamonix", "chamonix mont-blanc"],
     "display": "Chamonix Mont-Blanc", "lat": 45.9237, "lon": 6.8694, "state": "FR", "country": "FR", "elev": 1036,
     "postal_code": "74400", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["courchevel", "courchevel 1850"],
     "display": "Courchevel 1850", "lat": 45.3941, "lon": 6.6150, "state": "FR", "country": "FR", "elev": 1850,
     "postal_code": "73120", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["val d'isere", "val d isere", "val disere"],
     "display": "Val d'Isère", "lat": 45.4475, "lon": 6.9792, "state": "FR", "country": "FR", "elev": 1840,
     "postal_code": "73150", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["meribel", "méribel"],
     "display": "Méribel", "lat": 45.3968, "lon": 6.5666, "state": "FR", "country": "FR", "elev": 1400,
     "postal_code": "73550", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Switzerland
    {"names": ["zermatt"],
     "display": "Zermatt", "lat": 46.0207, "lon": 7.7491, "state": "CH", "country": "CH", "elev": 1620,
     "postal_code": "3920", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["verbier"],
     "display": "Verbier", "lat": 46.1002, "lon": 7.2265, "state": "CH", "country": "CH", "elev": 1515,
     "postal_code": "1936", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["davos", "davos klosters"],
     "display": "Davos", "lat": 46.8021, "lon": 9.8335, "state": "CH", "country": "CH", "elev": 1560,
     "postal_code": "7260", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Austria
    {"names": ["st anton", "st. anton", "saint anton", "st anton am arlberg"],
     "display": "St. Anton am Arlberg", "lat": 47.1296, "lon": 10.2682, "state": "AT", "country": "AT", "elev": 1304,
     "postal_code": "6580", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["ischgl"],
     "display": "Ischgl", "lat": 47.0120, "lon": 10.2913, "state": "AT", "country": "AT", "elev": 1377,
     "postal_code": "6561", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["kitzbuhel", "kitzbühel"],
     "display": "Kitzbühel", "lat": 47.4464, "lon": 12.3922, "state": "AT", "country": "AT", "elev": 762,
     "postal_code": "6370", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["lech", "lech zurs", "lech zürs", "lech/zürs"],
     "display": "Lech/Zürs", "lat": 47.2112, "lon": 10.1439, "state": "AT", "country": "AT", "elev": 1444,
     "postal_code": "6763", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Italy
    {"names": ["cortina", "cortina d'ampezzo"],
     "display": "Cortina d'Ampezzo", "lat": 46.5381, "lon": 12.1372, "state": "IT", "country": "IT", "elev": 1224,
     "postal_code": "32043", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["madonna di campiglio", "campiglio"],
     "display": "Madonna di Campiglio", "lat": 46.2270, "lon": 10.8270, "state": "IT", "country": "IT", "elev": 1522,
     "postal_code": "38086", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Andorra
    {"names": ["grandvalira", "soldeu", "andorra"],
     "display": "Grandvalira (Andorra)", "lat": 42.5769, "lon": 1.6678, "state": "AD", "country": "AD", "elev": 1849,
     "postal_code": "AD500", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # Europe, added Dec 2026 — Open-Meteo only. Coordinates from OpenStreetMap
    # (village or ski area); elev is the terrain height at that point
    {"names": ["tignes"],
     "display": "Tignes", "lat": 45.4692, "lon": 6.9083, "state": "FR", "country": "FR", "elev": 2088,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["val thorens"],
     "display": "Val Thorens", "lat": 45.2979, "lon": 6.5823, "state": "FR", "country": "FR", "elev": 2319,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["les arcs", "arc 1950", "arc 2000"],
     "display": "Les Arcs", "lat": 45.5763, "lon": 6.7812, "state": "FR", "country": "FR", "elev": 1714,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["la plagne", "plagne", "paradiski"],
     "display": "La Plagne", "lat": 45.5057, "lon": 6.6758, "state": "FR", "country": "FR", "elev": 1989,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["alpe d'huez", "alpe d huez", "alpe dhuez"],
     "display": "Alpe d'Huez", "lat": 45.0924, "lon": 6.0699, "state": "FR", "country": "FR", "elev": 1825,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["les deux alpes", "les 2 alpes", "deux alpes"],
     "display": "Les Deux Alpes", "lat": 45.0077, "lon": 6.1223, "state": "FR", "country": "FR", "elev": 1660,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["avoriaz", "portes du soleil"],
     "display": "Avoriaz", "lat": 46.1898, "lon": 6.7826, "state": "FR", "country": "FR", "elev": 1924,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["serre chevalier", "serre-chevalier"],
     "display": "Serre Chevalier", "lat": 44.9329, "lon": 6.5888, "state": "FR", "country": "FR", "elev": 1366,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["st moritz", "st. moritz", "saint moritz", "corviglia"],
     "display": "St. Moritz", "lat": 46.5080, "lon": 9.8185, "state": "CH", "country": "CH", "elev": 2490,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["engelberg", "titlis", "engelberg titlis"],
     "display": "Engelberg-Titlis", "lat": 46.7939, "lon": 8.3929, "state": "CH", "country": "CH", "elev": 1762,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["laax", "flims laax", "flims"],
     "display": "Laax", "lat": 46.8202, "lon": 9.2633, "state": "CH", "country": "CH", "elev": 1092,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["saas-fee", "saas fee"],
     "display": "Saas-Fee", "lat": 46.1073, "lon": 7.9247, "state": "CH", "country": "CH", "elev": 1800,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["andermatt", "andermatt sedrun", "gemsstock"],
     "display": "Andermatt", "lat": 46.6340, "lon": 8.5948, "state": "CH", "country": "CH", "elev": 1444,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["crans-montana", "crans montana"],
     "display": "Crans-Montana", "lat": 46.3130, "lon": 7.4794, "state": "CH", "country": "CH", "elev": 1543,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["grindelwald", "wengen", "jungfrau ski region", "grindelwald wengen"],
     "display": "Grindelwald-Wengen", "lat": 46.5864, "lon": 7.9617, "state": "CH", "country": "CH", "elev": 2049,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["solden", "sölden", "soelden"],
     "display": "Sölden", "lat": 46.9637, "lon": 11.0043, "state": "AT", "country": "AT", "elev": 1466,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["mayrhofen", "zillertal"],
     "display": "Mayrhofen", "lat": 47.1604, "lon": 11.8597, "state": "AT", "country": "AT", "elev": 662,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["saalbach", "hinterglemm", "saalbach hinterglemm", "skicircus"],
     "display": "Saalbach Hinterglemm", "lat": 47.3912, "lon": 12.6360, "state": "AT", "country": "AT", "elev": 1010,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["obergurgl", "hochgurgl", "obergurgl hochgurgl"],
     "display": "Obergurgl-Hochgurgl", "lat": 46.8712, "lon": 11.0282, "state": "AT", "country": "AT", "elev": 1897,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["schladming", "planai", "schladming dachstein"],
     "display": "Schladming", "lat": 47.3690, "lon": 13.7264, "state": "AT", "country": "AT", "elev": 1900,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["stubai glacier", "stubai", "stubaier gletscher"],
     "display": "Stubai Glacier", "lat": 46.9919, "lon": 11.1172, "state": "AT", "country": "AT", "elev": 2696,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["cervinia", "breuil-cervinia", "breuil cervinia"],
     "display": "Cervinia", "lat": 45.9369, "lon": 7.6290, "state": "IT", "country": "IT", "elev": 2013,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["val gardena", "selva", "wolkenstein", "dolomiti superski"],
     "display": "Val Gardena", "lat": 46.5552, "lon": 11.7601, "state": "IT", "country": "IT", "elev": 1571,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["livigno"],
     "display": "Livigno", "lat": 46.5360, "lon": 10.1328, "state": "IT", "country": "IT", "elev": 1829,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["sestriere", "via lattea", "vialattea"],
     "display": "Sestriere", "lat": 44.9575, "lon": 6.8820, "state": "IT", "country": "IT", "elev": 2038,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["courmayeur"],
     "display": "Courmayeur", "lat": 45.7855, "lon": 6.9707, "state": "IT", "country": "IT", "elev": 1196,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["garmisch", "garmisch-partenkirchen", "garmisch partenkirchen", "zugspitze"],
     "display": "Garmisch-Partenkirchen", "lat": 47.4738, "lon": 11.0611, "state": "DE", "country": "DE", "elev": 737,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["oberstdorf", "fellhorn", "nebelhorn", "kleinwalsertal"],
     "display": "Oberstdorf", "lat": 47.3493, "lon": 10.2268, "state": "DE", "country": "DE", "elev": 1750,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["hemsedal"],
     "display": "Hemsedal", "lat": 60.8511, "lon": 8.4902, "state": "NW", "country": "NO", "elev": 981,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["trysil"],
     "display": "Trysil", "lat": 61.3226, "lon": 12.1568, "state": "NW", "country": "NO", "elev": 817,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["åre", "are sweden", "åre sweden"],
     "display": "Åre", "lat": 63.4114, "lon": 13.0790, "state": "SE", "country": "SE", "elev": 876,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["levi", "levi lapland"],
     "display": "Levi", "lat": 67.8037, "lon": 24.8091, "state": "FI", "country": "FI", "elev": 205,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["baqueira", "baqueira beret", "baqueira-beret"],
     "display": "Baqueira-Beret", "lat": 42.6937, "lon": 0.9662, "state": "ES", "country": "ES", "elev": 2292,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["sierra nevada spain", "sierra nevada ski", "pradollano"],
     "display": "Sierra Nevada", "lat": 37.0943, "lon": -3.3991, "state": "ES", "country": "ES", "elev": 2155,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["jasna", "jasná", "chopok"],
     "display": "Jasná", "lat": 48.9803, "lon": 19.5960, "state": "SK", "country": "SK", "elev": 946,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["zakopane", "kasprowy wierch", "kasprowy"],
     "display": "Zakopane (Kasprowy Wierch)", "lat": 49.2373, "lon": 19.9733, "state": "PL", "country": "PL", "elev": 1629,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["bansko"],
     "display": "Bansko", "lat": 41.8118, "lon": 23.4634, "state": "BG", "country": "BG", "elev": 1119,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["kranjska gora"],
     "display": "Kranjska Gora", "lat": 46.4851, "lon": 13.7844, "state": "SI", "country": "SI", "elev": 808,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["spindleruv mlyn", "špindlerův mlýn", "spindl"],
     "display": "Špindlerův Mlýn", "lat": 50.7254, "lon": 15.6052, "state": "CZ", "country": "CZ", "elev": 726,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["poiana brasov", "poiana brașov"],
     "display": "Poiana Brașov", "lat": 45.5776, "lon": 25.5534, "state": "RO", "country": "RO", "elev": 1347,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["cairngorm", "cairngorm mountain", "cairngorms"],
     "display": "Cairngorm Mountain", "lat": 57.1333, "lon": -3.6699, "state": "GB", "country": "GB", "elev": 638,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["glencoe", "glencoe mountain"],
     "display": "Glencoe Mountain", "lat": 56.6325, "lon": -4.8271, "state": "GB", "country": "GB", "elev": 346,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    # =========================================================================
    # New Zealand — Open-Meteo only
    # =========================================================================
    {"names": ["coronet peak", "coronet peak nz"],
     "display": "Coronet Peak", "lat": -44.8788, "lon": 168.7016, "state": "NZ", "country": "NZ", "elev": 1649,
     "postal_code": "9300", "sc_id": 4424660, "snotel": None, "snotel_dist_mi": None},
    {"names": ["the remarkables", "remarkables", "remarkables nz"],
     "display": "The Remarkables", "lat": -45.0261, "lon": 168.7939, "state": "NZ", "country": "NZ", "elev": 1943,
     "postal_code": "9300", "sc_id": 615013, "snotel": None, "snotel_dist_mi": None},
    {"names": ["mt hutt", "mount hutt"],
     "display": "Mt. Hutt", "lat": -43.4667, "lon": 171.5333, "state": "NZ", "country": "NZ", "elev": 1100,
     "postal_code": "7700", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["cardrona", "cardrona alpine resort"],
     "display": "Cardrona Alpine Resort", "lat": -44.8500, "lon": 168.9500, "state": "NZ", "country": "NZ", "elev": 1260,
     "postal_code": "9382", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["treble cone"],
     "display": "Treble Cone", "lat": -44.6311, "lon": 168.8736, "state": "NZ", "country": "NZ", "elev": 1248,
     "postal_code": "9305", "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["ohau", "ohau snow fields"],
     "display": "Ohau Snow Fields", "lat": -44.2204, "lon": 169.7785, "state": "NZ", "country": "NZ", "elev": 1425,
     "postal_code": "7999", "sc_id": None, "snotel": None, "snotel_dist_mi": None},

    # -------------------------------------------------------------------------
    # South America — Open-Meteo only (season June–October)
    {"names": ["valle nevado"],
     "display": "Valle Nevado", "lat": -33.3530, "lon": -70.2487, "state": "CL", "country": "CL", "elev": 3020,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["la parva"],
     "display": "La Parva", "lat": -33.3335, "lon": -70.2899, "state": "CL", "country": "CL", "elev": 2743,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["el colorado", "farellones"],
     "display": "El Colorado", "lat": -33.3526, "lon": -70.3107, "state": "CL", "country": "CL", "elev": 2475,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["portillo", "ski portillo"],
     "display": "Portillo", "lat": -32.8353, "lon": -70.1289, "state": "CL", "country": "CL", "elev": 2869,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["nevados de chillan", "nevados de chillán", "chillan", "chillán"],
     "display": "Nevados de Chillán", "lat": -36.9042, "lon": -71.4104, "state": "CL", "country": "CL", "elev": 1700,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["corralco"],
     "display": "Corralco", "lat": -38.3996, "lon": -71.5574, "state": "CL", "country": "CL", "elev": 1679,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["cerro catedral", "catedral", "bariloche"],
     "display": "Cerro Catedral", "lat": -41.1669, "lon": -71.4643, "state": "AR", "country": "AR", "elev": 1454,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["las lenas", "las leñas"],
     "display": "Las Leñas", "lat": -35.1470, "lon": -70.0821, "state": "AR", "country": "AR", "elev": 2247,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["chapelco", "cerro chapelco"],
     "display": "Chapelco", "lat": -40.2099, "lon": -71.3047, "state": "AR", "country": "AR", "elev": 1596,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["cerro castor"],
     "display": "Cerro Castor", "lat": -54.7149, "lon": -67.9930, "state": "AR", "country": "AR", "elev": 648,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},

    # -------------------------------------------------------------------------
    # Australia — Open-Meteo only (season June–October)
    {"names": ["perisher"],
     "display": "Perisher", "lat": -36.4003, "lon": 148.4076, "state": "AU", "country": "AU", "elev": 1765,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["thredbo"],
     "display": "Thredbo", "lat": -36.5049, "lon": 148.3009, "state": "AU", "country": "AU", "elev": 1415,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["falls creek"],
     "display": "Falls Creek", "lat": -36.8620, "lon": 147.2770, "state": "AU", "country": "AU", "elev": 1506,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["mt buller", "mount buller", "buller"],
     "display": "Mt Buller", "lat": -37.1492, "lon": 146.4458, "state": "AU", "country": "AU", "elev": 1603,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["mt hotham", "mount hotham", "hotham"],
     "display": "Mt Hotham", "lat": -36.9919, "lon": 147.1485, "state": "AU", "country": "AU", "elev": 1727,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},

    # -------------------------------------------------------------------------
    # Other: Middle East, Caucasus, Central Asia, North Africa, Korea, China — Open-Meteo only
    {"names": ["dizin"],
     "display": "Dizin", "lat": 36.0318, "lon": 51.4178, "state": "IR", "country": "IR", "elev": 3089,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["shemshak"],
     "display": "Shemshak", "lat": 36.0029, "lon": 51.4942, "state": "IR", "country": "IR", "elev": 2691,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["tochal"],
     "display": "Tochal", "lat": 35.8855, "lon": 51.4069, "state": "IR", "country": "IR", "elev": 3660,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["gulmarg"],
     "display": "Gulmarg", "lat": 34.0392, "lon": 74.3758, "state": "IN", "country": "IN", "elev": 2849,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["palandoken", "palandöken"],
     "display": "Palandöken", "lat": 39.8465, "lon": 41.2837, "state": "TR", "country": "TR", "elev": 2527,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["uludag", "uludağ"],
     "display": "Uludağ", "lat": 40.1040, "lon": 29.1329, "state": "TR", "country": "TR", "elev": 1865,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["mzaar kfardebian", "mzaar", "faraya mzaar"],
     "display": "Mzaar Kfardebian", "lat": 33.9843, "lon": 35.8475, "state": "LB", "country": "LB", "elev": 2003,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["the cedars", "cedars of lebanon", "the cedars lebanon"],
     "display": "The Cedars", "lat": 34.2497, "lon": 36.0669, "state": "LB", "country": "LB", "elev": 2067,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["gudauri"],
     "display": "Gudauri", "lat": 42.5091, "lon": 44.4968, "state": "GE", "country": "GE", "elev": 3000,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["oukaimeden", "oukaïmeden"],
     "display": "Oukaïmeden", "lat": 31.1901, "lon": -7.8585, "state": "MR", "country": "MA", "elev": 2821,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["shymbulak", "chimbulak"],
     "display": "Shymbulak", "lat": 43.1285, "lon": 77.0814, "state": "KZ", "country": "KZ", "elev": 2276,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["yongpyong", "yong pyong"],
     "display": "Yongpyong", "lat": 37.6282, "lon": 128.6777, "state": "KR", "country": "KR", "elev": 946,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
    {"names": ["yabuli"],
     "display": "Yabuli", "lat": 44.7643, "lon": 128.4495, "state": "CN", "country": "CN", "elev": 536,
     "postal_code": None, "sc_id": None, "snotel": None, "snotel_dist_mi": None},
]


# ---------------------------------------------------------------------------
# State / region index — built once at import time
# ---------------------------------------------------------------------------

REGION_GROUPS: dict[str, list[str]] = {
    "US Rockies":       ["CO", "ID", "MT", "NM", "UT", "WY"],
    "US West Coast":    ["AK", "CA", "NV", "OR", "WA"],
    "US East":          ["ME", "NH", "VT"],
    "US Midwest":       ["MI", "MN", "WI"],
    "Canadian Rockies": ["AB", "BC", "QC"],
    "Japan":            ["HK", "AO", "IW", "YM", "FK", "GM", "NI", "NG"],
    "Europe":           ["AD", "AT", "BG", "CH", "CZ", "DE", "ES", "FI", "FR", "GB", "IT", "NW", "PL", "RO", "SE", "SI", "SK"],
    "New Zealand":      ["NZ"],
    "Australia":        ["AU"],
    "South America":    ["AR", "CL"],
    "Other":            ["CN", "GE", "IN", "IR", "KZ", "KR", "LB", "MR", "TR"],
}


def sort_name(name: str) -> str:
    """Sort key that ignores accents and case, so Sölden sorts with the S's, not after Z."""
    import unicodedata
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()


def get_resorts_by_region() -> dict[str, list[dict]]:
    """Returns {region_name: [resort_entries]} — resorts sorted alpha within each region."""
    from collections import defaultdict
    by_state: dict[str, list] = defaultdict(list)
    for entry in _RESORTS:
        by_state[entry["state"]].append(entry)
    result = {}
    for region, states in REGION_GROUPS.items():
        resorts = []
        for state in states:
            resorts.extend(by_state.get(state, []))
        if resorts:
            result[region] = sorted(resorts, key=lambda e: sort_name(e["display"]))
    return result


_RESORTS_BY_REGION: dict[str, list[dict]] = get_resorts_by_region()

# Build a fast lookup map from canonical name strings
_LOOKUP: dict[str, dict] = {}
for _entry in _RESORTS:
    for _alias in _entry["names"]:
        _LOOKUP[_alias] = _entry
_KEYS_LONGEST_FIRST: list[str] = sorted(_LOOKUP, key=len, reverse=True)


def query_for(name: str, state: str) -> str:
    """resort_query() for the resort with this display name and state."""
    for entry in _RESORTS:
        if entry["display"] == name and entry["state"] == state:
            return resort_query(entry)
    return name


def resort_query(entry: dict) -> str:
    """
    A lookup string that resolves back to exactly this resort.

    Used when a resort is picked from a numbered list. The display name isn't
    always unique or in the alias table ("Crystal Mountain" is in WA and MI;
    "Mt. Rose" has only the alias "mt rose"), so fall back to its first alias.
    """
    if _LOOKUP.get(entry["display"].lower()) is entry:
        return entry["display"]
    for name in entry["names"]:
        if _LOOKUP.get(name) is entry:
            return name
    return entry["names"][0]


class SnowResolver:
    """Resolves free-text location input to a ResortLocation."""

    def resolve(self, raw: str) -> ResortLocation:
        """
        Resolve a raw location string to a ResortLocation.
        Raises ValueError if resolution fails completely.
        """
        loc = self.match_known(raw)
        if loc:
            return loc

        # 3. Nominatim geocoding fallback
        loc = self._geocode_fallback(raw)
        if loc:
            return loc

        raise ValueError(f"Could not resolve location: {raw!r}")

    def match_known(self, raw: str) -> Optional[ResortLocation]:
        """Match against the resort table only (offline); None if no resort is named."""
        normalised = raw.strip().lower()

        # 1. Exact match
        entry = _LOOKUP.get(normalised)
        if entry:
            return _entry_to_location(entry)

        # 2. Whole-word match, longest alias first: an alias inside the input
        #    ("what's the snow like at vail?"), or the input as the start of an
        #    alias ("mammoth" → "mammoth mountain"). Word boundaries stop short
        #    inputs like "ok" matching inside "revelstoke".
        for key in _KEYS_LONGEST_FIRST:
            e = _LOOKUP[key]
            if (re.search(rf"\b{re.escape(key)}\b", normalised)
                    or (len(normalised) >= 4 and re.match(rf"{re.escape(normalised)}\b", key))):
                logger.debug("[resolver] Fuzzy match %r → %r", normalised, e["display"])
                return _entry_to_location(e)
        return None

    @staticmethod
    def _geocode_fallback(raw: str) -> Optional[ResortLocation]:
        """Use Nominatim to resolve an unknown location."""
        try:
            from geopy.geocoders import Nominatim
            geo = Nominatim(user_agent="bluesky-snowbot/1.0")
            result = geo.geocode(raw, timeout=10)
            if result is None:
                return None
            logger.debug("[resolver] Nominatim resolved %r → %s", raw, result.address)
            # Extract state code from address components if possible
            address = getattr(result, "raw", {}).get("address", {})
            state = (address.get("state_code") or address.get("state") or "")[:2].upper()
            return ResortLocation(
                name=result.address.split(",")[0].strip(),
                lat=result.latitude,
                lon=result.longitude,
                state=state,
                country=address.get("country_code", "US").upper(),
            )
        except ImportError:
            logger.warning("[resolver] geopy not installed; Nominatim fallback unavailable")
            return None
        except Exception as exc:
            logger.warning("[resolver] Nominatim fallback failed for %r: %s", raw, describe(exc))
            return None


def _entry_to_location(entry: dict) -> ResortLocation:
    return ResortLocation(
        name=entry["display"],
        lat=entry["lat"],
        lon=entry["lon"],
        state=entry["state"],
        country=entry.get("country", "US"),
        elevation_m=entry.get("elev"),
        postal_code=entry.get("postal_code"),
        snocountry_id=entry.get("sc_id"),
        snotel_triplet=entry.get("snotel"),
        snotel_dist_mi=entry.get("snotel_dist_mi"),
    )
