"""
gis_service/api/gis_api.py
--------------------------
FastAPI router for the GIS/Terrain Service.

Design reference:
  "The GIS/Terrain Service provides lightweight terrain and route information
   required during trip allocation."

  Three functions only:
    1. Destination coordinate lookup
    2. Terrain analysis
    3. Difficulty scoring

  Plus live tracking interpretation during active trips.

Endpoints:
  POST /gis/terrain          -- full terrain analysis for a trip destination
  POST /gis/terrain/batch    -- terrain analysis for multiple trips at once
  GET  /gis/terrain/{trip_id} -- get cached terrain data for a trip
  POST /gis/live-tracking    -- interpret GPS coordinates during active trip
  GET  /gis/coordinates      -- resolve destination to coordinates only
  GET  /gis/suitability      -- get vehicle hint for a terrain score

Design principles:
  - No business logic here — only routing and HTTP translation
  - All heavy lifting in the engines
  - use_mock=True by default — set use_mock=False for real API calls
  - Every response includes is_mock flag so callers know data source
"""

from fastapi import APIRouter, HTTPException, Query, status

from gis_service.models import (
    TerrainRequest,
    TerrainResponse,
    LiveTrackingRequest,
    LiveTrackingResponse,
    BatchTerrainRequest,
    BatchTerrainResponse,
    VehicleHint,
)
from gis_service.engines.route_request_processor import resolve_coordinates
from gis_service.engines.terrain_analysis_engine import analyse_terrain
from gis_service.engines.vehicle_suitability_mapping_module import (
    map_to_vehicle_hint,
    build_terrain_response,
    get_hint_description,
)


router = APIRouter(prefix="/gis", tags=["GIS / Terrain"])


# ===========================================================================
# HELPER
# ===========================================================================

def _full_pipeline(
    trip_id: str,
    destination: str,
    use_mock: bool = True,
) -> TerrainResponse:
    """
    Runs the full GIS pipeline for a destination:
      1. route_request_processor  -> coordinates
      2. terrain_analysis_engine  -> terrain metadata + difficulty score
      3. vehicle_suitability_mapping_module -> vehicle hint + response

    Design reference:
      "Fleet Management Service sends a destination location
       -> GIS Service retrieves coordinates
       -> queries [APIs] for terrain characteristics
       -> computes Terrain Difficulty Score
       -> returns structured metadata"

    Raises HTTPException on failure.
    """
    # Step 1 -- Resolve coordinates
    coord_result = resolve_coordinates(destination)
    if not coord_result["success"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=coord_result["errors"],
        )

    coordinates = coord_result["coordinates"]

    # Step 2 -- Analyse terrain
    terrain_result = analyse_terrain(coordinates, use_mock=use_mock)  # type: ignore[call-arg]
    if not terrain_result["success"]:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=terrain_result["errors"],
        )

    # Step 3 -- Build response with vehicle hint
    response = build_terrain_response(
        trip_id=trip_id,
        destination=destination,
        metadata=terrain_result["metadata"],
        is_mock=terrain_result["is_mock"],
    )

    return response


# ===========================================================================
# TERRAIN ANALYSIS ENDPOINTS
# ===========================================================================

@router.post(
    "/terrain",
    response_model=TerrainResponse,
    status_code=status.HTTP_200_OK,
    summary="Full terrain analysis for a trip destination",
    description=(
        "Runs the full GIS pipeline: destination → coordinates → terrain data "
        "→ difficulty score → vehicle hint. "
        "Called by Fleet Management during trip allocation. "
        "Set use_mock=false to use real Open-Elevation and Overpass APIs."
    ),
)
def analyse_trip_terrain(
    data: TerrainRequest,
    use_mock: bool = Query(default=False, description="Use mock data (no API calls)"),
):
    return _full_pipeline(data.trip_id, data.destination, use_mock=use_mock)


@router.post(
    "/terrain/batch",
    response_model=BatchTerrainResponse,
    status_code=status.HTTP_200_OK,
    summary="Terrain analysis for multiple trips at once",
    description=(
        "Processes multiple terrain requests in a single call. "
        "Failed requests are collected in the 'failed' list — "
        "they do not cause the entire batch to fail."
    ),
)
def analyse_batch_terrain(
    data: BatchTerrainRequest,
    use_mock: bool = Query(default=False, description="Use mock data (no API calls)"),
):
    results = []
    failed  = []

    for request in data.requests:
        try:
            response = _full_pipeline(
                request.trip_id,
                request.destination,
                use_mock=use_mock,
            )
            results.append(response)
        except HTTPException as e:
            failed.append({
                "trip_id":     request.trip_id,
                "destination": request.destination,
                "error":       str(e.detail),
            })

    return BatchTerrainResponse(results=results, failed=failed)


# ===========================================================================
# LIVE TRACKING ENDPOINT
# ===========================================================================

@router.post(
    "/live-tracking",
    response_model=LiveTrackingResponse,
    status_code=status.HTTP_200_OK,
    summary="Interpret GPS coordinates during an active trip",
    description=(
        "Called periodically during ONGOING trips to interpret the driver's "
        "current GPS position. Returns elevation and nearest place name. "
        "Set use_mock=false for real elevation data."
    ),
)
def interpret_live_position(
    data: LiveTrackingRequest,
    use_mock: bool = Query(default=False, description="Use mock data (no API calls)"),
):
    """
    Design reference:
      "During active trips, GIS interprets GPS coordinates for basic live tracking"

    Uses the terrain analysis engine to get elevation and road context
    for the current GPS position.
    """
    from gis_service.models import Coordinates

    coordinates = Coordinates(
        latitude=data.latitude,
        longitude=data.longitude,
        place_name="Current Position",
    )

    terrain_result = analyse_terrain(coordinates, use_mock=use_mock)  # type: ignore[call-arg]

    if not terrain_result["success"]:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=terrain_result["errors"],
        )

    metadata = terrain_result["metadata"]

    return LiveTrackingResponse(
        trip_id=data.trip_id,
        latitude=data.latitude,
        longitude=data.longitude,
        elevation_meters=metadata.elevation.elevation_meters,
        road_type=metadata.road.road_type,
        nearest_place=metadata.coordinates.place_name,
        terrain_type=metadata.elevation.terrain_type,
    )


# ===========================================================================
# UTILITY ENDPOINTS
# ===========================================================================

@router.get(
    "/coordinates",
    status_code=status.HTTP_200_OK,
    summary="Resolve a destination to GPS coordinates",
    description=(
        "Converts a destination string (place name, district, address) "
        "to GPS coordinates using the Nominatim geocoder (OpenStreetMap). "
        "Checks the Lesotho locations cache first — no API call needed "
        "for known destinations."
    ),
)
def get_coordinates(
    destination: str = Query(..., description="Place name, district or address"),
):
    result = resolve_coordinates(destination)
    if not result["success"]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=result["errors"],
        )
    coords = result["coordinates"]
    return {
        "destination":    destination,
        "latitude":       coords.latitude,
        "longitude":      coords.longitude,
        "place_name":     coords.place_name,
        "display_name":   coords.display_name,
        "source":         result["source"],
    }


@router.get(
    "/suitability",
    status_code=status.HTTP_200_OK,
    summary="Get vehicle hint for a terrain difficulty score",
    description=(
        "Converts a numeric terrain difficulty score (0.0-1.0) to a "
        "vehicle hint. Useful for inspection and debugging. "
        "Thresholds: 0.00-0.30=sedan_ok, 0.30-0.55=suv_preferred, "
        "0.55-0.80=4x4_required, 0.80-1.00=specialist_required."
    ),
)
def get_vehicle_suitability(
    score: float = Query(..., ge=0.0, le=1.0, description="Terrain difficulty score"),
):
    hint        = map_to_vehicle_hint(score)
    description = get_hint_description(hint)
    return {
        "terrain_difficulty_score": score,
        "vehicle_hint":             hint,
        "description":              description,
    }



@router.get(
    "/reverse",
    status_code=status.HTTP_200_OK,
    summary="Reverse geocode a GPS point to a human-readable place name",
    description=(
        "Converts lat/lon coordinates to a readable place name (address, "
        "place). Used by the employee trip-creation map picker to fill the "
        "'pickup_location' / 'destination' labels when the user taps a spot. "
        "Uses Nominatim with a 1s rate limit. Returns a best-effort name — "
        "safe to display as a fallback if unavailable."
    ),
)
def reverse_geocode(
    lat: float = Query(..., ge=-90.0, le=90.0,  description="Latitude"),
    lon: float = Query(..., ge=-180.0, le=180.0, description="Longitude"),
):
    import httpx, time, logging
    log = logging.getLogger("govride.gis.reverse")

    NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
    USER_AGENT = "GovRide-AI/1.0 (government fleet management system)"
    params = {"lat": lat, "lon": lon, "format": "json", "zoom": 16, "addressdetails": 1}
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en"}

    try:
        time.sleep(1.1)  # Respect Nominatim rate limit
        r = httpx.get(NOMINATIM_URL, params=params, headers=headers, timeout=10)
        r.raise_for_status()
        j = r.json() or {}
        display = j.get("display_name") or ""
        name    = j.get("name") or (display.split(",")[0] if display else "")
        addr    = j.get("address", {}) or {}
        if not name:
            name = (
                addr.get("road") or addr.get("suburb") or addr.get("village")
                or addr.get("town") or addr.get("city") or addr.get("county")
                or addr.get("state") or "Selected point"
            )
        return {
            "latitude":     lat,
            "longitude":    lon,
            "place_name":   name,
            "display_name": display,
            "address":      addr,
            "source":       "nominatim",
        }
    except Exception as exc:
        log.warning(f"[GIS reverse] {lat},{lon} failed: {exc}")
        # Graceful fallback — never break the UI for a reverse geocode miss
        return {
            "latitude":     lat,
            "longitude":    lon,
            "place_name":   f"Location ({lat:.4f}, {lon:.4f})",
            "display_name": f"{lat:.5f}, {lon:.5f}",
            "address":      {},
            "source":       "fallback",
        }


@router.get(
    "/districts",
    status_code=status.HTTP_200_OK,
    summary="Get all Lesotho districts with terrain profiles",
    description=(
        "Returns all 10 Lesotho districts with their terrain difficulty scores, "
        "GPS centroids, distance from Maseru, and vehicle hints. "
        "Used by the frontend to populate district dropdowns and show terrain info."
    ),
)
def get_all_districts():
    from gis_service.engines.route_request_processor import LESOTHO_LOCATIONS as KNOWN_LOCATIONS
    from fleet_management.models import DISTRICT_MASERU_KM, DISTRICT_AREA_KM2

    # All 10 Lesotho districts with pre-computed TDS estimates
    # Derived from terrain_analysis_engine elevation/road factors
    DISTRICT_PROFILES = {
        "maseru":         {"tds": 0.15, "description": "Urban/peri-urban flat terrain"},
        "berea":          {"tds": 0.35, "description": "Central hills, mixed roads"},
        "leribe":         {"tds": 0.30, "description": "Northern lowlands"},
        "mafeteng":       {"tds": 0.28, "description": "Southern lowlands"},
        "mohale's hoek":  {"tds": 0.50, "description": "Southern highlands foothills"},
        "quthing":        {"tds": 0.62, "description": "Steep mountain terrain"},
        "qacha's nek":    {"tds": 0.72, "description": "Extreme mountain, remote"},
        "mokhotlong":     {"tds": 0.64, "description": "High altitude, extreme terrain"},
        "thaba-tseka":    {"tds": 0.61, "description": "Central mountain, serious off-road"},
        "butha-buthe":    {"tds": 0.45, "description": "Northern foothills"},
    }

    districts = []
    for k, profile in DISTRICT_PROFILES.items():
        coords = KNOWN_LOCATIONS.get(k)
        tds    = profile["tds"]
        hint   = map_to_vehicle_hint(tds)
        districts.append({
            "name":                    k,
            "display":                 k.title(),
            "lat":                     coords.latitude  if coords else -29.3167,
            "lon":                     coords.longitude if coords else 27.4833,
            "description":             profile["description"],
            "tds_estimate":            tds,
            "vehicle_hint":            hint.value,
            "distance_from_maseru_km": DISTRICT_MASERU_KM.get(k, 50),
            "area_km2":                DISTRICT_AREA_KM2.get(k, 2000),
        })
    return {"districts": districts}


@router.get(
    "/health",
    status_code=status.HTTP_200_OK,
    summary="GIS service health check",
)
def gis_health():
    return {
        "service":     "GovRide GIS/Terrain Service",
        "status":      "healthy",
        "data_sources": [
            "Nominatim (OpenStreetMap) — geocoding",
            "Open-Elevation (NASA SRTM) — elevation",
            "Overpass API (OpenStreetMap) — road type",
        ],
    }