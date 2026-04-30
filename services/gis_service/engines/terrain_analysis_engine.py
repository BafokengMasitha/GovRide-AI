"""
gis_service/engines/terrain_analysis_engine.py
-----------------------------------------------
Responsible for:
  1. Querying Open-Elevation API for elevation data at destination coordinates
  2. Querying Overpass API (OpenStreetMap) for road type near destination
  3. Computing elevation gain relative to Maseru (capital, baseline = 1600m)
  4. Classifying terrain type (flat/hilly/mountainous/extreme)
  5. Computing the unified Terrain Difficulty Score (0.0 - 1.0)

Design reference:
  "Terrain Analysis Engine:
   - Uses coordinates to query Google Maps terrain/elevation endpoints
   - Extracts surface/road type information
   - Computes elevation change / slope difficulty
   - Produces the unified Terrain Difficulty Score
   - Generates minimal terrain metadata"

  We use:
    Open-Elevation API -- free, no key, uses SRTM satellite elevation data (NASA)
    Overpass API       -- free, no key, queries OpenStreetMap road data

Terrain Difficulty Score Formula:
  score = (elevation_factor * 0.5) + (road_factor * 0.5)

  elevation_factor:
    Based on elevation gain from Maseru baseline (1600m).
    Max considered gain: 1500m
    elevation_factor = min(1.0, elevation_gain / 1500)

  road_factor:
    paved   -> 0.1
    gravel  -> 0.4
    dirt    -> 0.7
    offroad -> 1.0
    unknown -> 0.5

  Consistent with fleet management TERRAIN_THRESHOLDS:
    0.00-0.30 -> sedan_ok
    0.30-0.55 -> suv_preferred
    0.55-0.80 -> 4x4_required
    0.80-1.00 -> specialist_required
"""

import time
import logging
import httpx
from typing import Optional

logger = logging.getLogger(__name__)

from gis_service.models import (
    Coordinates,
    ElevationData,
    RoadData,
    RoadType,
    TerrainType,
    TerrainMetadata,
)


# ===========================================================================
# CONSTANTS
# ===========================================================================

OPEN_ELEVATION_URL   = "https://api.open-elevation.com/api/v1/lookup"
OVERPASS_API_URL     = "https://overpass-api.de/api/interpreter"
REQUEST_TIMEOUT      = 15
RATE_LIMIT_DELAY     = 1.0

MASERU_ELEVATION_M   = 1600.0
MAX_ELEVATION_GAIN_M = 1500.0

HIGHWAY_TO_ROAD_TYPE: dict[str, RoadType] = {
    "motorway":     RoadType.PAVED,
    "trunk":        RoadType.PAVED,
    "primary":      RoadType.PAVED,
    "secondary":    RoadType.PAVED,
    "tertiary":     RoadType.GRAVEL,
    "unclassified": RoadType.GRAVEL,
    "residential":  RoadType.GRAVEL,
    "service":      RoadType.GRAVEL,
    "track":        RoadType.DIRT,
    "path":         RoadType.DIRT,
    "footway":      RoadType.DIRT,
    "bridleway":    RoadType.DIRT,
    "steps":        RoadType.DIRT,
}

SURFACE_TO_ROAD_TYPE: dict[str, RoadType] = {
    "asphalt":     RoadType.PAVED,
    "paved":       RoadType.PAVED,
    "concrete":    RoadType.PAVED,
    "cobblestone": RoadType.PAVED,
    "gravel":      RoadType.GRAVEL,
    "dirt":        RoadType.DIRT,
    "earth":       RoadType.DIRT,
    "mud":         RoadType.DIRT,
    "sand":        RoadType.DIRT,
    "unpaved":     RoadType.DIRT,
    "grass":       RoadType.DIRT,
    "ground":      RoadType.DIRT,
}

ROAD_DIFFICULTY: dict[RoadType, float] = {
    RoadType.PAVED:    0.1,
    RoadType.GRAVEL:   0.4,
    RoadType.DIRT:     0.7,
    RoadType.OFFROAD:  1.0,
    RoadType.UNKNOWN:  0.5,
}

ROAD_DESCRIPTIONS: dict[RoadType, str] = {
    RoadType.PAVED:    "Paved road -- suitable for all vehicles",
    RoadType.GRAVEL:   "Gravel/unpaved road -- light off-road capability recommended",
    RoadType.DIRT:     "Dirt track -- serious off-road capability required",
    RoadType.OFFROAD:  "No formal road -- specialist vehicle required",
    RoadType.UNKNOWN:  "Road type could not be determined",
}


# ===========================================================================
# MOCK DATA
# ===========================================================================

MOCK_ELEVATIONS: dict[str, float] = {
    "maseru":          1600.0,
    "thaba-tseka":     2200.0,
    "mokhotlong":      2350.0,
    "qacha's nek":     1900.0,
    "butha-buthe":     1750.0,
    "leribe":          1650.0,
    "mafeteng":        1600.0,
    "mohale's hoek":   1550.0,
    "quthing":         1550.0,
    "semonkong":       2300.0,
    "katse":           2050.0,
    "roma":            1800.0,
}

MOCK_ROAD_TYPES: dict[str, RoadType] = {
    "maseru":          RoadType.PAVED,
    "thaba-tseka":     RoadType.GRAVEL,
    "mokhotlong":      RoadType.DIRT,
    "qacha's nek":     RoadType.DIRT,
    "butha-buthe":     RoadType.GRAVEL,
    "leribe":          RoadType.PAVED,
    "mafeteng":        RoadType.PAVED,
    "mohale's hoek":   RoadType.GRAVEL,
    "quthing":         RoadType.GRAVEL,
    "semonkong":       RoadType.DIRT,
    "katse":           RoadType.GRAVEL,
    "roma":            RoadType.PAVED,
}


def _get_mock_elevation(place_name: str) -> float:
    place_lower = place_name.lower()
    for key, elevation in MOCK_ELEVATIONS.items():
        if key in place_lower or place_lower in key:
            return elevation
    return MASERU_ELEVATION_M


def _get_mock_road_type(place_name: str) -> RoadType:
    place_lower = place_name.lower()
    for key, road_type in MOCK_ROAD_TYPES.items():
        if key in place_lower or place_lower in key:
            return road_type
    return RoadType.GRAVEL


# ===========================================================================
# ELEVATION QUERY
# ===========================================================================

def _query_open_elevation(latitude: float, longitude: float) -> Optional[float]:
    """
    Queries the Open-Elevation API for elevation at given coordinates.
    Uses SRTM (NASA) satellite elevation data with ~90m resolution.
    Returns elevation in metres, or None if query fails.
    """
    payload = {
        "locations": [{"latitude": latitude, "longitude": longitude}]
    }
    try:
        time.sleep(RATE_LIMIT_DELAY)
        response = httpx.post(
            OPEN_ELEVATION_URL,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        import json as _json
        data      = _json.loads(response.text)
        elevation = float(data["results"][0]["elevation"])
        logger.info(f"[Open-Elevation] lat={latitude:.4f}, lon={longitude:.4f} → {elevation}m")
        return elevation
    except (httpx.HTTPError, httpx.TimeoutException, KeyError, ValueError) as e:
        logger.warning(f"[Open-Elevation] Request failed: {e}")
        return None


# ===========================================================================
# ROAD TYPE QUERY
# ===========================================================================

def _query_overpass_road_type(
    latitude: float,
    longitude: float,
) -> tuple[RoadType, Optional[str], Optional[str]]:
    """
    Queries the Overpass API (OpenStreetMap) for the nearest road
    within 500m of the given coordinates.
    Returns (RoadType, highway_tag, surface_tag).
    """
    query = f"""
    [out:json][timeout:10];
    way(around:500,{latitude},{longitude})[highway];
    out tags 1;
    """
    try:
        time.sleep(RATE_LIMIT_DELAY)
        response = httpx.post(
            OVERPASS_API_URL,
            data={"data": query},
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        import json as _json
        data = _json.loads(response.text)

        if not data.get("elements"):
            return RoadType.OFFROAD, None, None

        tags        = data["elements"][0].get("tags", {})
        highway_tag = tags.get("highway")
        surface_tag = tags.get("surface")

        if surface_tag and surface_tag in SURFACE_TO_ROAD_TYPE:
            road_type = SURFACE_TO_ROAD_TYPE[surface_tag]
        elif highway_tag and highway_tag in HIGHWAY_TO_ROAD_TYPE:
            road_type = HIGHWAY_TO_ROAD_TYPE[highway_tag]
        else:
            road_type = RoadType.UNKNOWN

        logger.info(
            f"[Overpass] lat={latitude:.4f}, lon={longitude:.4f} → "
            f"road_type={road_type.value}, highway={highway_tag}, surface={surface_tag}"
        )
        return road_type, highway_tag, surface_tag

    except (httpx.HTTPError, httpx.TimeoutException, KeyError, ValueError) as e:
        logger.warning(f"[Overpass] Request failed: {e}")
        return RoadType.UNKNOWN, None, None


# ===========================================================================
# TERRAIN CLASSIFICATION
# ===========================================================================

def _classify_terrain(
    elevation_m: float,
    elevation_gain_m: float,
    road_type: RoadType,
) -> TerrainType:
    """
    Classifies terrain type based on elevation gain and road type.

    Design reference: Lesotho's geography context.
      Urban       : low elevation gain + paved road
      Flat        : 0-100m gain
      Hilly       : 100-300m gain
      Mountainous : 300-600m gain
      Extreme     : 600m+ gain
    """
    if elevation_gain_m < 50 and road_type == RoadType.PAVED:
        return TerrainType.URBAN
    if elevation_gain_m < 100:
        return TerrainType.FLAT
    if elevation_gain_m < 300:
        return TerrainType.HILLY
    if elevation_gain_m < 600:
        return TerrainType.MOUNTAINOUS
    return TerrainType.EXTREME


# ===========================================================================
# DIFFICULTY SCORE
# ===========================================================================

def _compute_difficulty_score(
    elevation_gain_m: float,
    road_type: RoadType,
) -> float:
    """
    Computes the unified Terrain Difficulty Score (0.0 - 1.0).

    Formula:
      score = (elevation_factor * 0.5) + (road_factor * 0.5)

    elevation_factor = min(1.0, elevation_gain / MAX_ELEVATION_GAIN_M)
    road_factor      = from ROAD_DIFFICULTY table
    """
    elevation_factor = min(1.0, elevation_gain_m / MAX_ELEVATION_GAIN_M)
    road_factor      = ROAD_DIFFICULTY.get(road_type, 0.5)
    score            = (elevation_factor * 0.5) + (road_factor * 0.5)
    return round(min(1.0, max(0.0, score)), 4)


# ===========================================================================
# MAIN FUNCTION
# ===========================================================================

def analyse_terrain(
    coordinates: Coordinates,
    use_mock: bool = False,
) -> dict:
    """
    Performs full terrain analysis for a set of coordinates.

    Steps:
      1. Get elevation at destination (Open-Elevation API or mock)
      2. Compute elevation gain from Maseru baseline
      3. Get road type near destination (Overpass API or mock)
      4. Classify terrain type
      5. Compute Terrain Difficulty Score

    Args:
      coordinates: resolved from route_request_processor
      use_mock: skip API calls and use mock data (for development/testing)

    Returns a dict with:
      - success (bool)
      - metadata (TerrainMetadata | None)
      - is_mock (bool)
      - errors (list[str])
    """
    place_name = coordinates.place_name or coordinates.display_name or "Unknown"
    is_mock    = use_mock

    # Step 1 -- Get elevation
    if use_mock:
        elevation_m = _get_mock_elevation(place_name)
        road_type   = _get_mock_road_type(place_name)
        highway_tag = None
        surface_tag = None
    else:
        elevation_m = _query_open_elevation(coordinates.latitude, coordinates.longitude)
        if elevation_m is None:
            elevation_m = _get_mock_elevation(place_name)
            is_mock     = True

        road_type, highway_tag, surface_tag = _query_overpass_road_type(
            coordinates.latitude, coordinates.longitude
        )
        if road_type in [RoadType.UNKNOWN, RoadType.OFFROAD]:
            mock_road = _get_mock_road_type(place_name)
            if mock_road != RoadType.GRAVEL:  # Only override if we have specific data
                road_type = mock_road
                is_mock   = True

    # Step 2 -- Elevation gain from Maseru
    elevation_gain_m = max(0.0, elevation_m - MASERU_ELEVATION_M)

    # Step 3 -- Classify terrain
    terrain_type = _classify_terrain(elevation_m, elevation_gain_m, road_type)

    # Step 4 -- Difficulty score
    difficulty_score = _compute_difficulty_score(elevation_gain_m, road_type)

    logger.info(
        f"[Terrain] place='{place_name}' | "
        f"elevation={elevation_m}m, gain={elevation_gain_m}m | "
        f"road={road_type.value} | "
        f"score={difficulty_score} | "
        f"mock={is_mock}"
    )

    metadata = TerrainMetadata(
        coordinates=coordinates,
        elevation=ElevationData(
            elevation_meters=elevation_m,
            elevation_gain_meters=elevation_gain_m,
            terrain_type=terrain_type,
        ),
        road=RoadData(
            road_type=road_type,
            highway_tag=highway_tag,
            surface_tag=surface_tag,
            road_description=ROAD_DESCRIPTIONS.get(road_type, ""),
        ),
        terrain_difficulty_score=difficulty_score,
    )

    return {
        "success":  True,
        "metadata": metadata,
        "is_mock":  is_mock,
        "errors":   [],
    }