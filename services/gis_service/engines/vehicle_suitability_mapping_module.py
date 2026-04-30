"""
gis_service/engines/vehicle_suitability_mapping_module.py
----------------------------------------------------------
Responsible for:
  1. Converting the Terrain Difficulty Score into a structured vehicle hint
  2. Producing the final TerrainResponse to return to Fleet Management

Design reference:
  "Vehicle Suitability Mapping Module:
   Converts Difficulty Score into a structured hint for the Allocation Engine"

  This module is the bridge between the GIS service and the Fleet Management
  Allocation Engine. It takes the raw terrain metadata and produces the
  structured output that Fleet Management needs to make allocation decisions.

  The vehicle hint thresholds are identical to those defined in the fleet
  management vehicle_suitability_module.py to ensure consistency:
    0.00 - 0.30: sedan_ok           (flat/urban)
    0.30 - 0.55: suv_preferred      (light off-road)
    0.55 - 0.80: 4x4_required       (serious terrain)
    0.80 - 1.00: specialist_required (extreme terrain)

  These thresholds are based on:
    Bekker (Theory of Land Locomotion, 1956)
    UN Vehicle Management Manual (2021)
    Lesotho geographic context

Integration with Fleet Management:
  The TerrainResponse returned by this module is consumed by:
    1. fleet_management trip_request_processor._stub_gis_terrain_score()
       (currently stubbed — replaced by real GIS call when integrated)
    2. vehicle_suitability_module.apply_suitability_to_trip()
       (writes vehicle_hint onto TripRequest)
    3. heuristic_allocation_engine._select_best_vehicle()
       (uses vehicle_hint to filter vehicles)
"""

from gis_service.models import (
    TerrainMetadata,
    TerrainResponse,
    VehicleHint,
)


# ===========================================================================
# VEHICLE HINT THRESHOLDS
# Must be consistent with fleet_management/vehicle_suitability_module.py
# ===========================================================================

TERRAIN_TO_HINT: list[tuple[float, float, VehicleHint]] = [
    (0.00, 0.30, VehicleHint.SEDAN_OK),
    (0.30, 0.55, VehicleHint.SUV_PREFERRED),
    (0.55, 0.80, VehicleHint.FOUR_BY_FOUR_REQUIRED),
    (0.80, 1.01, VehicleHint.SPECIALIST_REQUIRED),
]


# ===========================================================================
# HINT DESCRIPTIONS
# Human-readable explanation of each vehicle hint.
# Included in the response for transparency.
# ===========================================================================

HINT_DESCRIPTIONS: dict[VehicleHint, str] = {
    VehicleHint.SEDAN_OK: (
        "Flat or urban terrain. Standard sedan suitable. "
        "Paved or good gravel roads."
    ),
    VehicleHint.SUV_PREFERRED: (
        "Light off-road terrain. SUV recommended. "
        "Gravel roads or mild inclines."
    ),
    VehicleHint.FOUR_BY_FOUR_REQUIRED: (
        "Serious off-road terrain. 4x4 required. "
        "Steep grades, rough tracks or mountainous roads."
    ),
    VehicleHint.SPECIALIST_REQUIRED: (
        "Extreme terrain. Specialist vehicle required. "
        "No formal road, deep mud, or high altitude."
    ),
}


# ===========================================================================
# CORE FUNCTION
# ===========================================================================

def map_to_vehicle_hint(terrain_difficulty_score: float) -> VehicleHint:
    """
    Converts a numeric Terrain Difficulty Score to a vehicle hint.

    Design reference:
      "Converts Difficulty Score into a structured hint for the Allocation Engine"

    Thresholds match fleet_management/vehicle_suitability_module.py exactly
    to ensure the two services speak the same language.
    """
    for lower, upper, hint in TERRAIN_TO_HINT:
        if lower <= terrain_difficulty_score < upper:
            return hint
    return VehicleHint.SPECIALIST_REQUIRED


def build_terrain_response(
    trip_id: str,
    destination: str,
    metadata: TerrainMetadata,
    is_mock: bool = False,
) -> TerrainResponse:
    """
    Builds the final TerrainResponse to return to Fleet Management.

    This is the structured output that Fleet Management consumes:
      - Destination coordinates
      - Road type / roughness indicators
      - Elevation gain
      - Terrain Difficulty Score
      - Vehicle hint for the Allocation Engine

    Design reference:
      "GIS returns to Fleet Management:
         - Destination coordinates
         - Road type / roughness indicators
         - Elevation gain
         - Terrain Difficulty Score"
    """
    vehicle_hint = map_to_vehicle_hint(metadata.terrain_difficulty_score)

    return TerrainResponse(
        trip_id=trip_id,
        destination=destination,

        # Coordinates
        latitude=metadata.coordinates.latitude,
        longitude=metadata.coordinates.longitude,
        place_name=metadata.coordinates.place_name,

        # Elevation
        elevation_meters=metadata.elevation.elevation_meters,
        elevation_gain_meters=metadata.elevation.elevation_gain_meters,
        terrain_type=metadata.elevation.terrain_type,

        # Road
        road_type=metadata.road.road_type,
        road_description=metadata.road.road_description,

        # Scoring
        terrain_difficulty_score=metadata.terrain_difficulty_score,
        vehicle_hint=vehicle_hint,

        # Metadata
        is_mock=is_mock,
    )


def get_hint_description(vehicle_hint: VehicleHint) -> str:
    """Returns the human-readable description of a vehicle hint."""
    return HINT_DESCRIPTIONS.get(vehicle_hint, "Unknown terrain category.")