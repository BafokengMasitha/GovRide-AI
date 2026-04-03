"""
fleet_management/engines/trip_request_processor.py
----------------------------------------------------
Responsible for:
  1. Validating incoming trip requests from employees
  2. Creating and storing TripRequest objects
  3. Detecting routine trips (same user + same destination seen before)

This engine does NOT approve or allocate — it only creates and validates.
Approval is handled by the Admin Manager via the allocation flow.

In-memory store is used for now (TRIP_REQUESTS list).
Replace with a database layer when moving to production.
"""

from datetime import datetime
from typing import Optional
from uuid import uuid4

from fleet_management.models import (
    TripRequest,
    TripStatus,
    TripRequestIn,
    User,
    UserRole,
)
from fleet_management.engines.vehicle_suitability_module import apply_suitability_to_trip


# ===========================================================================
# IN-MEMORY STORES
# Replace these with DB calls in production.
# ===========================================================================

TRIP_REQUESTS: list[TripRequest] = []

EMPLOYEES: list[User] = [
    User(user_id="U001", name="Thabo Mohapi",    role=UserRole.EMPLOYEE, ministry_id="M001"),
    User(user_id="U002", name="Molupi Lekhanya", role=UserRole.EMPLOYEE, ministry_id="M002"),
    User(user_id="U003", name="Palesa Ramollo",  role=UserRole.EMPLOYEE, ministry_id="M001"),
]


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _get_employee(user_id: str) -> Optional[User]:
    """Returns the employee User object or None if not found."""
    return next((u for u in EMPLOYEES if u.user_id == user_id), None)


def _generate_request_id() -> str:
    """Generates a unique trip request ID in the format TR-XXXXXX."""
    return f"TR-{uuid4().hex[:6].upper()}"


def _is_routine_trip(user_id: str, destination: str) -> bool:
    """
    Detects if this user has made a completed trip to the same destination before.
    A trip is considered 'routine' if the same user has at least 2 prior
    completed trips to the same destination.

    Returns True if routine, False otherwise.
    """
    prior_trips = [
        t for t in TRIP_REQUESTS
        if t.user_id == user_id
        and t.destination.strip().lower() == destination.strip().lower()
        and t.status == TripStatus.COMPLETED
    ]
    return len(prior_trips) >= 2


def _validate_trip_input(data: TripRequestIn) -> list[str]:
    """
    Validates the trip request input fields.
    Returns a list of error messages. Empty list means input is valid.
    """
    errors = []

    if not data.destination.strip():
        errors.append("Destination cannot be empty.")

    if not data.pickup_location.strip():
        errors.append("Pickup location cannot be empty.")

    if not data.purpose.strip():
        errors.append("Trip purpose cannot be empty.")

    if data.trip_date < datetime.now():
        errors.append("Trip date cannot be in the past.")

    if data.passengers < 1:
        errors.append("Passenger count must be at least 1.")

    if data.pickup_location.strip().lower() == data.destination.strip().lower():
        errors.append("Pickup location and destination cannot be the same.")

    return errors


# ===========================================================================
# GIS INTEGRATION — TERRAIN DIFFICULTY SCORING
# Calls the GIS service pipeline to get real terrain data.
# Falls back to mock data if the GIS service is unavailable.
# ===========================================================================

def _get_gis_terrain_score(destination: str) -> float:
    """
    Calls the GIS service pipeline to compute the Terrain Difficulty Score.

    Design reference:
      "GIS Service computes Terrain Difficulty Score
       -> Vehicle Suitability Module converts score -> vehicle_hint
       -> Allocation Engine uses vehicle_hint to filter vehicles"

    Pipeline:
      1. route_request_processor.resolve_coordinates() -> Coordinates
      2. terrain_analysis_engine.analyse_terrain()     -> TerrainMetadata
      3. Returns terrain_difficulty_score from metadata

    Uses mock=True to avoid API calls during trip creation.
    The GIS API endpoint handles real API calls when explicitly requested.

    Falls back gracefully if any step fails.
    """
    try:
        from gis_service.engines.route_request_processor import resolve_coordinates
        from gis_service.engines.terrain_analysis_engine import analyse_terrain

        # Step 1 -- Resolve coordinates (uses cache for known Lesotho locations)
        coord_result = resolve_coordinates(destination)
        if not coord_result["success"]:
            return 0.25  # Default: light urban/paved

        # Step 2 -- Analyse terrain (use_mock=True for fast, no API calls)
        terrain_result = analyse_terrain(
            coord_result["coordinates"],
            use_mock=True,  # type: ignore[call-arg]
        )
        if not terrain_result["success"]:
            return 0.25

        return terrain_result["metadata"].terrain_difficulty_score

    except Exception:
        # GIS service unavailable -- return safe default
        return 0.25


# ===========================================================================
# MAIN PROCESSOR FUNCTIONS
# ===========================================================================

def create_trip_request(data: TripRequestIn) -> dict:
    """
    Validates and creates a new TripRequest from employee input.

    Steps:
      1. Check the employee exists
      2. Validate all input fields
      3. Detect if this is a routine trip
      4. Create and store the TripRequest
      5. Return a structured result with trip details and routine flag

    Returns a dict with keys:
      - success (bool)
      - trip (TripRequest | None)
      - is_routine (bool)
      - errors (list[str])
    """

    # Step 1 — Verify employee exists
    employee = _get_employee(data.user_id)
    if not employee:
        return {
            "success": False,
            "trip": None,
            "is_routine": False,
            "errors": [f"Employee with ID '{data.user_id}' not found."],
        }

    # Step 2 — Validate input
    errors = _validate_trip_input(data)
    if errors:
        return {
            "success": False,
            "trip": None,
            "is_routine": False,
            "errors": errors,
        }

    # Step 3 — Detect routine trip
    is_routine = _is_routine_trip(data.user_id, data.destination)

    # Step 4 — Build and store the TripRequest
    trip = TripRequest(
        request_id=_generate_request_id(),
        user_id=data.user_id,
        pickup_location=data.pickup_location.strip(),
        destination=data.destination.strip(),
        trip_date=data.trip_date,
        purpose=data.purpose.strip(),
        passengers=data.passengers,
        status=TripStatus.PENDING,
        created_at=datetime.now(),
    )

    TRIP_REQUESTS.append(trip)

    # Step 5 — Apply terrain suitability via GIS stub
    # Design reference:
    #   "GIS Service computes Terrain Difficulty Score
    #    -> Vehicle Suitability Module converts score -> vehicle_hint
    #    -> Allocation Engine uses vehicle_hint to filter vehicles"
    # The stub derives a score from the destination name.
    # Replace with real GIS call when gis_service/ is integrated.
    terrain_score = _get_gis_terrain_score(data.destination)
    apply_suitability_to_trip(trip.request_id, terrain_score, trip=trip)

    # Step 6 — Return result
    return {
        "success": True,
        "trip": trip,
        "is_routine": is_routine,
        "terrain_difficulty_score": terrain_score,
        "vehicle_hint": trip.vehicle_hint,
        "errors": [],
    }


def get_trip(request_id: str) -> Optional[TripRequest]:
    """Fetches a single trip by its request ID. Returns None if not found."""
    return next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)


def get_trips_by_user(user_id: str) -> list[TripRequest]:
    """Returns all trips submitted by a specific employee."""
    return [t for t in TRIP_REQUESTS if t.user_id == user_id]


def get_trips_by_status(status: TripStatus) -> list[TripRequest]:
    """Returns all trips currently in a given status."""
    return [t for t in TRIP_REQUESTS if t.status == status]