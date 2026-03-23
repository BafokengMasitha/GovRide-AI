"""
fleet_management/engines/trip_request_processor.py
----------------------------------------------------
Responsible for:
  1. Validating incoming trip requests from employees
  2. Creating and storing TripRequest objects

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
# MAIN PROCESSOR FUNCTIONS
# ===========================================================================

def create_trip_request(data: TripRequestIn) -> dict:
    """
    Validates and creates a new TripRequest from employee input.

    Steps:
      1. Check the employee exists
      2. Validate all input fields
      3. Create and store the TripRequest
      4. Return a structured result with trip details  flag

    Returns a dict with keys:
      - success (bool)
      - trip (TripRequest | None)
      - errors (list[str])
    """

    # Step 1 — Verify employee exists
    employee = _get_employee(data.user_id)
    if not employee:
        return {
            "success": False,
            "trip": None,
            "errors": [f"Employee with ID '{data.user_id}' not found."],
        }

    # Step 2 — Validate input
    errors = _validate_trip_input(data)
    if errors:
        return {
            "success": False,
            "trip": None,
            "errors": errors,
        }


    # Step 3 — Build and store the TripRequest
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

    # Step 4 — Return result
    return {
        "success": True,
        "trip": trip,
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