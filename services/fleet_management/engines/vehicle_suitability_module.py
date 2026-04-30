"""
fleet_management/engines/vehicle_suitability_module.py
-------------------------------------------------------
Responsible for:
  1. Converting a numeric Terrain Difficulty Score (0.0-1.0) into a
     structured vehicle hint for the Allocation Engine
  2. Computing per-vehicle-type suitability scores (0.0-1.0)
  3. Writing the hint and score onto the TripRequest

Design reference:
  - "Vehicle Suitability Module"
  - "Converts Difficulty Score into a structured hint for the Allocation Engine"
  - "Ensures the right vehicle type is assigned to each terrain"
  - "Generates suitability score"

Flow:
  GIS Service computes Terrain Difficulty Score
    -> Vehicle Suitability Module converts score -> vehicle_hint + suitability_scores
    -> Allocation Engine uses vehicle_hint to filter vehicles
    -> Optimization Engine uses suitability_scores to rank vehicles precisely

Terrain Difficulty Thresholds:
  Based on Bekker (Theory of Land Locomotion, 1956) — foundational reference
  for off-road vehicle capability — and UN Vehicle Management Manual (2021)
  which uses a 4-tier trafficability system for field operations.

  0.00 - 0.30: Paved/urban — flat roads, tarmac       -> sedan_ok
  0.30 - 0.55: Light off-road — gravel, mild inclines -> suv_preferred
  0.55 - 0.80: Serious off-road — steep, rough tracks -> 4x4_required
  0.80 - 1.00: Extreme — no road, deep mud, altitude  -> specialist_required

  Matches Lesotho's geography:
    Maseru (urban/flat)                     -> 0.0-0.3  -> sedan_ok
    Mafeteng foothills                      -> 0.3-0.55 -> suv_preferred
    Thaba-Tseka / Mokhotlong districts      -> 0.55-0.8 -> 4x4_required
    Remote Maluti mountain areas            -> 0.8-1.0  -> specialist_required

Per-Vehicle Suitability Scores:
  Based on Bekker (1956) and UN Vehicle Management Manual (2021).
  Each vehicle type gets a score (0.0-1.0) per terrain band showing
  how well-suited it is. Used by the Optimization Engine for precise ranking.
"""

from fleet_management.models import TripRequest, VehicleType


# ===========================================================================
# TERRAIN THRESHOLDS
# ===========================================================================

TERRAIN_THRESHOLDS = [
    (0.00, 0.30, "sedan_ok"),
    (0.30, 0.55, "suv_preferred"),
    (0.55, 0.80, "4x4_required"),
    (0.80, 1.01, "specialist_required"),  # 1.01 to include 1.0
]


# ===========================================================================
# SUITABILITY SCORE TABLES
# Per-vehicle-type suitability scores per terrain band.
# Reference: Bekker (1956), UN Vehicle Management Manual (2021)
#
# Scoring logic:
#   1.0 = ideal vehicle for this terrain
#   0.7 = acceptable, minor performance compromise
#   0.4 = possible but not recommended
#   0.1 = very poor — risk of getting stuck or damage
#   0.0 = not suitable — should not be used
# ===========================================================================

SUITABILITY_TABLE: dict[str, dict[str, float]] = {
    "sedan_ok": {
        VehicleType.SEDAN.value:       1.0,   # Ideal — paved roads
        VehicleType.SUV.value:         0.9,   # Works well, slight overkill
        VehicleType.FOUR_BY_FOUR.value: 0.8,  # Works, unnecessary capability
        VehicleType.MINIBUS.value:     0.85,  # Fine for flat urban terrain
        VehicleType.TRUCK.value:       0.6,   # Possible but inefficient
    },
    "suv_preferred": {
        VehicleType.SEDAN.value:       0.4,   # Possible but not recommended
        VehicleType.SUV.value:         1.0,   # Ideal — designed for this
        VehicleType.FOUR_BY_FOUR.value: 0.95, # Excellent, slight overkill
        VehicleType.MINIBUS.value:     0.5,   # Possible on good gravel
        VehicleType.TRUCK.value:       0.65,  # Manageable
    },
    "4x4_required": {
        VehicleType.SEDAN.value:       0.1,   # Very poor — risk of damage
        VehicleType.SUV.value:         0.5,   # Manageable but not ideal
        VehicleType.FOUR_BY_FOUR.value: 1.0,  # Ideal — built for this
        VehicleType.MINIBUS.value:     0.2,   # Poor — low clearance
        VehicleType.TRUCK.value:       0.7,   # Acceptable for freight
    },
    "specialist_required": {
        VehicleType.SEDAN.value:       0.0,   # Not suitable
        VehicleType.SUV.value:         0.2,   # Very risky
        VehicleType.FOUR_BY_FOUR.value: 0.5,  # Possible but high risk
        VehicleType.MINIBUS.value:     0.0,   # Not suitable
        VehicleType.TRUCK.value:       0.4,   # Depends on truck spec
    },
}


# ===========================================================================
# CORE FUNCTIONS
# ===========================================================================

def compute_vehicle_suitability(terrain_difficulty_score: float) -> dict:
    """
    Converts a numeric terrain difficulty score into a vehicle hint
    and per-vehicle suitability scores.

    Design reference:
      "Converts Difficulty Score into a structured hint for the
       Allocation Engine"
      "Generates suitability score"

    Args:
      terrain_difficulty_score: float between 0.0 and 1.0

    Returns a dict with:
      - vehicle_hint: str (sedan_ok / suv_preferred / 4x4_required /
                          specialist_required)
      - terrain_difficulty_score: float (echoed back)
      - terrain_band: str (human-readable description)
      - suitability_scores: dict[vehicle_type -> float]
      - recommended_types: list[str] (types scoring >= 0.7)
    """
    # Clamp to valid range
    score = max(0.0, min(1.0, terrain_difficulty_score))

    # Determine hint from threshold bands
    vehicle_hint = "sedan_ok"
    for lower, upper, hint in TERRAIN_THRESHOLDS:
        if lower <= score < upper:
            vehicle_hint = hint
            break

    # Get suitability scores for this hint
    suitability_scores = SUITABILITY_TABLE.get(vehicle_hint, {})

    # Terrain band description
    terrain_band_map = {
        "sedan_ok":            "Paved/urban — flat roads, tarmac",
        "suv_preferred":       "Light off-road — gravel, mild inclines",
        "4x4_required":        "Serious off-road — steep grades, rough tracks",
        "specialist_required": "Extreme — no formal road, deep mud, high altitude",
    }

    # Recommended types — those scoring >= 0.7
    recommended_types = [
        vehicle_type
        for vehicle_type, s_score in suitability_scores.items()
        if s_score >= 0.7
    ]

    return {
        "vehicle_hint": vehicle_hint,
        "terrain_difficulty_score": round(score, 4),
        "terrain_band": terrain_band_map.get(vehicle_hint, "Unknown"),
        "suitability_scores": suitability_scores,
        "recommended_types": recommended_types,
    }


def apply_suitability_to_trip(trip_id: str, terrain_difficulty_score: float, trip: TripRequest | None = None) -> dict:
    """
    Computes vehicle suitability and writes the results onto the TripRequest.

    Called by the trip_request_processor after creating a trip (passing the
    trip object directly to avoid circular imports), or by the GIS service
    passing a trip_id for lookup.

    Design reference:
      "GIS Service computes Terrain Difficulty Score
         -> Vehicle Suitability Module converts score -> vehicle_hint
         -> Allocation Engine uses vehicle_hint to filter vehicles"

    Returns a dict with the full suitability result plus trip confirmation.
    """
    if trip is None:
        # Lazy import to avoid circular dependency
        from fleet_management.engines.trip_request_processor import get_trip
        trip = get_trip(trip_id)

    if not trip:
        return {
            "success": False,
            "errors": [f"Trip '{trip_id}' not found."]
        }

    suitability = compute_vehicle_suitability(terrain_difficulty_score)

    # Write onto the trip
    trip.terrain_difficulty_score = suitability["terrain_difficulty_score"]
    trip.vehicle_hint             = suitability["vehicle_hint"]

    return {
        "success": True,
        "trip_id": trip_id,
        **suitability,
        "message": (
            f"Vehicle suitability computed. "
            f"Hint '{suitability['vehicle_hint']}' applied to trip."
        ),
    }


def get_suitability_for_score(terrain_difficulty_score: float) -> dict:
    """
    Standalone lookup — returns suitability data for a given score
    without applying it to any trip.

    Used by the Fleet Manager dashboard and GIS service for inspection.
    """
    return compute_vehicle_suitability(terrain_difficulty_score)