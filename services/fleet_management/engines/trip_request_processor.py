"""
fleet_management/engines/trip_request_processor.py
----------------------------------------------------
Responsible for:
  1. Validating incoming trip requests from employees
  2. Creating and storing TripRequest objects
  3. Detecting routine trips (same user + same destination seen before)

PATCH 2026-04-23:
  - Trip creation now accepts GPS coordinates from the map picker.
  - When coords are provided, the GIS terrain score is computed from the
    coords directly — no geocoding step.
  - District fields are fully optional. Bug at `data.district` removed
    (that property was tied to district-only mode).
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from fleet_management.engines.notification_helper import notify
from fleet_management.models import (
    TripRequest,
    TripStatus,
    TripRequestIn,
    User,
    UserRole,
    EmployeeCategory,
)
from fleet_management.engines.vehicle_suitability_module import apply_suitability_to_trip


# ===========================================================================
# DB-BACKED STORES
# ===========================================================================

TRIP_REQUESTS: list[TripRequest] = []
_TRIPS_INITIALIZED = False


def _ensure_trips_loaded():
    global _TRIPS_INITIALIZED
    if _TRIPS_INITIALIZED:
        return
    try:
        from database.db_loaders import load_trip_requests
        active = load_trip_requests(active_only=True)
        TRIP_REQUESTS.extend(active)
    except Exception as exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] Could not load trips from DB: {exc}")
    _TRIPS_INITIALIZED = True


_EMPLOYEE_CACHE: list[User] = []
_EMPLOYEES_LOADED = False


def get_employee_pool() -> list[User]:
    global _EMPLOYEE_CACHE, _EMPLOYEES_LOADED
    if _EMPLOYEES_LOADED:
        return _EMPLOYEE_CACHE
    try:
        from database.db_loaders import load_user_pool
        _EMPLOYEE_CACHE = load_user_pool(role="employee")
        _EMPLOYEE_CACHE += load_user_pool(role="hr_employee")
    except Exception as exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] Could not load employees from DB: {exc}")
    _EMPLOYEES_LOADED = True
    return _EMPLOYEE_CACHE


def __getattr__(name: str):
    if name == "EMPLOYEES":
        return get_employee_pool()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _get_employee(user_id: str) -> Optional[User]:
    return next((u for u in get_employee_pool() if u.user_id == user_id), None)


def _generate_request_id() -> str:
    return f"TR-{uuid4().hex[:6].upper()}"


def _is_routine_trip(user_id: str, destination: str) -> bool:
    _ensure_trips_loaded()
    prior_trips = [
        t for t in TRIP_REQUESTS
        if t.user_id == user_id
        and t.destination.strip().lower() == destination.strip().lower()
        and t.status == TripStatus.COMPLETED
    ]
    return len(prior_trips) >= 2


def _validate_trip_input(data: TripRequestIn) -> list[str]:
    """
    Validates trip request input.
    Coordinates are preferred but not required — a free-text destination
    is still accepted for legacy clients.
    """
    errors = []

    if not data.destination.strip():
        errors.append("Destination cannot be empty.")

    if not data.pickup_location.strip():
        errors.append("Pickup location cannot be empty.")

    if not data.purpose.strip():
        errors.append("Trip purpose cannot be empty.")

    if data.trip_date < datetime.now(tz=timezone.utc):
        errors.append("Trip date cannot be in the past.")

    if data.passengers < 1:
        errors.append("Passenger count must be at least 1.")

    if data.pickup_location.strip().lower() == data.destination.strip().lower():
        errors.append("Pickup location and destination cannot be the same.")

    # If coords are provided for one end, they must be provided for both
    # and must be a valid lat/lon range.
    def _invalid_coord(lat, lon):
        if lat is None or lon is None:
            return False
        return not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0)

    if _invalid_coord(data.pickup_latitude, data.pickup_longitude):
        errors.append("Pickup coordinates are out of range.")
    if _invalid_coord(data.destination_latitude, data.destination_longitude):
        errors.append("Destination coordinates are out of range.")

    # Partial coords — one end but not the other is a UI bug; reject it.
    pu_has = data.pickup_latitude is not None and data.pickup_longitude is not None
    ds_has = data.destination_latitude is not None and data.destination_longitude is not None
    if pu_has != ds_has and (pu_has or ds_has):
        errors.append("Provide map coordinates for both pickup and destination.")

    return errors


# ===========================================================================
# GIS INTEGRATION — TERRAIN DIFFICULTY SCORING
# Accepts either coords (preferred) or a place name (legacy).
# ===========================================================================

def _get_gis_terrain_score(
    destination: str,
    destination_latitude:  Optional[float] = None,
    destination_longitude: Optional[float] = None,
) -> float:
    """
    Computes the Terrain Difficulty Score for the trip's destination.

    Priority:
      1. If GPS coords are provided, use them directly — no geocoding needed.
      2. Otherwise, geocode the destination text via Nominatim + cache.

    Returns a safe default (0.25 → "light urban/paved") on any failure.
    """
    try:
        from gis_service.engines.terrain_analysis_engine import analyse_terrain
        from gis_service.models import Coordinates

        coords = None

        if destination_latitude is not None and destination_longitude is not None:
            # Map-picked coords — bypass geocoding entirely
            coords = Coordinates(
                latitude=destination_latitude,
                longitude=destination_longitude,
                place_name=destination or "Destination",
            )
        else:
            # Legacy path — geocode the text
            from gis_service.engines.route_request_processor import resolve_coordinates
            coord_result = resolve_coordinates(destination)
            if not coord_result["success"]:
                return 0.25
            coords = coord_result["coordinates"]

        terrain_result = analyse_terrain(coords, use_mock=False)  # type: ignore[call-arg]
        if not terrain_result["success"]:
            return 0.25

        return terrain_result["metadata"].terrain_difficulty_score

    except Exception:
        return 0.25


# ===========================================================================
# MAIN PROCESSOR FUNCTIONS
# ===========================================================================

def create_trip_request(data: TripRequestIn) -> dict:
    """
    Validates and creates a new TripRequest from employee input.
    Supports both map-picked coords (preferred) and text-only fallback.
    """
    # Step 1 — Verify requestor exists across all allowed roles
    from fleet_management.engines.heuristic_allocation_engine import (
        ADMIN_MANAGERS, FLEET_MANAGERS, DRIVER_POOL
    )
    employee   = _get_employee(data.user_id)
    admin_mgr  = next((a for a in ADMIN_MANAGERS if a.user_id == data.user_id), None)
    fleet_mgr  = next((f for f in FLEET_MANAGERS if f.user_id == data.user_id), None)
    driver_usr = next((d for d in DRIVER_POOL if d.driver_id == data.user_id), None)

    requestor = employee or admin_mgr or fleet_mgr or driver_usr
    if not requestor:
        return {
            "success": False,
            "trip": None,
            "is_routine": False,
            "errors": [
                f"User '{data.user_id}' is not authorised to submit trip requests. "
                f"Standby providers cannot request government fleet trips."
            ],
        }

    requestor_role = (
        "admin_manager"  if admin_mgr  else
        "fleet_manager"  if fleet_mgr  else
        "driver"         if driver_usr else
        "employee"
    )

    # Step 2a — Same-day active-trip conflict check
    trip_date_val = data.trip_date.date() if hasattr(data.trip_date, 'date') else data.trip_date
    active_statuses = {"pending", "approved", "allocated", "ongoing", "arriving"}
    conflict = next(
        (t for t in TRIP_REQUESTS
         if t.user_id == data.user_id
         and t.status.value in active_statuses
         and (t.trip_date.date() if hasattr(t.trip_date, 'date') else t.trip_date) == trip_date_val),
        None
    )
    if conflict:
        return {
            "success": False,
            "trip": None,
            "is_routine": False,
            "errors": [
                f"You already have an active trip ({conflict.request_id}) to "
                f"{conflict.destination} on this date. "
                f"Please wait for it to complete before requesting another trip on the same day."
            ],
        }

    # Step 2b — Validate input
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
        pickup_latitude=data.pickup_latitude,
        pickup_longitude=data.pickup_longitude,
        destination_latitude=data.destination_latitude,
        destination_longitude=data.destination_longitude,
        pickup_district=data.pickup_district or None,
        destination_district=data.destination_district or None,
        trip_date=data.trip_date,
        purpose=data.purpose.strip(),
        passengers=data.passengers,
        status=TripStatus.PENDING,
        is_return_trip=getattr(data, 'is_return_trip', False),
        created_at=datetime.now(tz=timezone.utc),
    )

    TRIP_REQUESTS.append(trip)
    try:
        from database.db_loaders import persist_trip
        persist_trip(trip)
    except Exception as _exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] persist_trip failed: {_exc}")

    # Step 4b — Auto-approve Admin Manager and Fleet Manager trips
    if requestor_role in ("admin_manager", "fleet_manager"):
        trip.status      = TripStatus.APPROVED
        trip.approved_by = data.user_id
        trip.approved_at = datetime.now(tz=timezone.utc)

    # Step 5 — Apply terrain suitability via GIS
    # Use coords directly if available; otherwise geocode the text.
    terrain_score = _get_gis_terrain_score(
        data.destination,
        destination_latitude=data.destination_latitude,
        destination_longitude=data.destination_longitude,
    )
    apply_suitability_to_trip(trip.request_id, terrain_score, trip=trip)

    # Step 5b — Auto-allocate immediately for auto-approved trips
    if requestor_role in ("admin_manager", "fleet_manager"):
        try:
            from fleet_management.engines.heuristic_allocation_engine import auto_allocate
            alloc_result = auto_allocate(trip)
            import logging
            logging.getLogger(__name__).info(
                f"[TripProcessor] Auto-alloc for {trip.request_id}: "
                f"success={alloc_result.get('success')} status={trip.status}"
            )
        except Exception as e:
            import logging, traceback
            logging.getLogger(__name__).error(
                f"[TripProcessor] Auto-allocation failed for {trip.request_id}: {e} "
                f"{traceback.format_exc()}"
            )

    # Step 6 — Notify Admin Manager
    if requestor_role == "employee" and employee:
        try:
            from fleet_management.engines.heuristic_allocation_engine import ADMIN_MANAGERS
            admin = next(
                (a for a in ADMIN_MANAGERS if a.ministry_id == employee.ministry_id),
                None
            )
            if admin:
                notify(
                    recipient_id=admin.user_id,
                    message_type="trip_approved",
                    message=(
                        f"New trip request from {employee.name} to "
                        f"{trip.destination} on {trip.trip_date.strftime('%d %b %Y')} "
                        f"is awaiting your approval."
                    ),
                    trip_id=trip.request_id,
                )
        except Exception:
            pass

    # Step 7 — Return result
    return {
        "success": True,
        "trip": trip,
        "is_routine": is_routine,
        "terrain_difficulty_score": terrain_score,
        "vehicle_hint": trip.vehicle_hint,
        "errors": [],
    }


def get_trip(request_id: str) -> Optional[TripRequest]:
    _ensure_trips_loaded()
    return next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)


def get_trips_by_user(user_id: str) -> list[TripRequest]:
    return [t for t in TRIP_REQUESTS if t.user_id == user_id]


def get_trips_by_status(status: TripStatus) -> list[TripRequest]:
    return [t for t in TRIP_REQUESTS if t.status == status]


def get_trips_by_ministry(ministry_id: str) -> list[TripRequest]:
    from fleet_management.engines.trip_request_processor import get_employee_pool
    ministry_user_ids = {e.user_id for e in get_employee_pool() if e.ministry_id == ministry_id}
    return [t for t in TRIP_REQUESTS if t.user_id in ministry_user_ids]


def get_trips_by_driver(driver_id: str) -> list[TripRequest]:
    return [t for t in TRIP_REQUESTS if t.assigned_driver_id == driver_id]
