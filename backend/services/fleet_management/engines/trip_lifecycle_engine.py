"""
fleet_management/engines/trip_lifecycle_engine.py
--------------------------------------------------
Responsible for:
  1. Starting a trip — driver authenticates with token
  2. Updating live GPS coordinates during an ongoing trip
  3. Driver marking arrival at destination
  4. Employee confirming receipt — closes the trip as COMPLETED
  5. Releasing vehicle and driver back to AVAILABLE on completion

Design reference:
  - "Trip state machine, status updates, live tracking"
  - "During active trips, GIS interprets GPS coordinates for basic live tracking"
  - Two-step completion: driver marks arrived -> employee confirms -> COMPLETED
  - This two-step ensures both operational practicality (driver knows when
    they've arrived) and governance accountability (employee confirms receipt)

State machine:
  ALLOCATED
    -> [driver authenticates token]
  ONGOING
    -> [GPS coordinates updated continuously]
    -> [driver marks arrived]
  ARRIVING
    -> [employee confirms receipt]
  COMPLETED
"""

from datetime import datetime
from typing import Optional

from fleet_management.models import (
    TripStatus,
    VehicleStatus,
    DriverStatus,
)
from fleet_management.engines.trip_request_processor import get_trip
from fleet_management.engines.token_generator_engine import consume_token
from fleet_management.engines.heuristic_allocation_engine import (
    VEHICLE_POOL,
    DRIVER_POOL,
)


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _get_vehicle(vehicle_id: str):
    return next((v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id), None)


def _get_driver(driver_id: str):
    return next((d for d in DRIVER_POOL if d.driver_id == driver_id), None)


def _release_vehicle_and_driver(vehicle_id: Optional[str], driver_id: Optional[str]) -> None:
    """
    Releases the vehicle and driver back to AVAILABLE when a trip completes.

    Design note:
      This is called on COMPLETED (not on ARRIVING) because the vehicle
      and driver are still committed to the trip until the employee confirms.
      Releasing early would allow double-allocation before the trip is truly done.
    """
    if vehicle_id:
        vehicle = _get_vehicle(vehicle_id)
        if vehicle:
            vehicle.current_status = VehicleStatus.AVAILABLE

    if driver_id:
        driver = _get_driver(driver_id)
        if driver:
            driver.status = DriverStatus.AVAILABLE
            driver.current_vehicle_id = None


# ===========================================================================
# STEP 1 — DRIVER AUTHENTICATES & STARTS TRIP
# ===========================================================================

def start_trip(trip_id: str, token_value: str) -> dict:
    """
    Driver authenticates using the token to start the trip.
    Delegates token validation to the token_generator_engine.

    Design reference:
      "Driver scans or enters token to start the trip."
      "Token is consumed — cannot be reused."

    On success:
      - Token is consumed (marked as used)
      - Trip moves from ALLOCATED -> ONGOING
      - started_at timestamp is recorded

    Validation:
      1. Trip must exist
      2. Trip must be ALLOCATED
      3. Token must be valid (delegated to consume_token)
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status != TripStatus.ALLOCATED:
        return {
            "success": False,
            "errors": [
                f"Trip '{trip_id}' cannot be started. "
                f"Current status: {trip.status}."
            ]
        }

    # Delegate token validation to the token engine
    token_result = consume_token(trip_id, token_value)
    if not token_result["success"]:
        return {"success": False, "errors": token_result["errors"]}

    # Move trip to ONGOING
    trip.status = TripStatus.ONGOING
    trip.started_at = datetime.now()

    return {
        "success": True,
        "trip_id": trip_id,
        "status": TripStatus.ONGOING,
        "started_at": trip.started_at,
        "message": "Trip started successfully.",
    }


# ===========================================================================
# STEP 2 — LIVE GPS TRACKING
# ===========================================================================

def update_gps(trip_id: str, latitude: float, longitude: float) -> dict:
    """
    Updates the live GPS position of an ongoing trip.

    Design reference:
      "During active trips, GIS interprets GPS coordinates for basic live tracking."

    Called periodically by the driver's device during the trip.
    Each update appends to gps_track (the full route history) and
    updates current_latitude/current_longitude (the latest position).

    The GIS service will later interpret these coordinates for terrain
    context and route validation — for now we store them cleanly.

    Validation:
      1. Trip must exist
      2. Trip must be ONGOING — GPS updates only make sense for active trips
      3. Coordinates must be within valid ranges
         Latitude:  -90  to  90
         Longitude: -180 to 180
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status != TripStatus.ONGOING:
        return {
            "success": False,
            "errors": [
                f"Cannot update GPS — trip '{trip_id}' is not ongoing. "
                f"Current status: {trip.status}."
            ]
        }

    if not (-90 <= latitude <= 90):
        return {"success": False, "errors": ["Latitude must be between -90 and 90."]}

    if not (-180 <= longitude <= 180):
        return {"success": False, "errors": ["Longitude must be between -180 and 180."]}

    # Append to full route history and update current position
    trip.gps_track.append((latitude, longitude))
    trip.current_latitude = latitude
    trip.current_longitude = longitude

    return {
        "success": True,
        "trip_id": trip_id,
        "current_latitude": latitude,
        "current_longitude": longitude,
        "total_points_recorded": len(trip.gps_track),
    }


# ===========================================================================
# STEP 3 — DRIVER MARKS ARRIVED
# ===========================================================================

def driver_mark_arrived(trip_id: str, driver_id: str) -> dict:
    """
    Driver marks that they have arrived at the destination.
    Moves trip from ONGOING -> ARRIVING.

    Design reference:
      "Driver marks arrived -> Employee confirms received -> Trip COMPLETED"
      This step triggers the employee confirmation requirement.

    On success:
      - Trip moves from ONGOING -> ARRIVING
      - arrived_at timestamp is recorded
      - Employee is expected to confirm receipt to complete the trip

    Validation:
      1. Trip must exist
      2. Trip must be ONGOING
      3. Driver must be the one assigned to this trip
         (prevents another driver from marking someone else's trip)
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status != TripStatus.ONGOING:
        return {
            "success": False,
            "errors": [
                f"Trip '{trip_id}' cannot be marked as arrived. "
                f"Current status: {trip.status}."
            ]
        }

    # Ensure the driver marking arrival is the one assigned to this trip
    if trip.assigned_driver_id != driver_id:
        return {
            "success": False,
            "errors": [
                f"Driver '{driver_id}' is not assigned to trip '{trip_id}'. "
                "Only the assigned driver can mark arrival."
            ]
        }

    trip.status = TripStatus.ARRIVING
    trip.arrived_at = datetime.now()

    return {
        "success": True,
        "trip_id": trip_id,
        "status": TripStatus.ARRIVING,
        "arrived_at": trip.arrived_at,
        "message": "Driver marked as arrived. Awaiting employee confirmation.",
    }


# ===========================================================================
# STEP 4 — EMPLOYEE CONFIRMS RECEIPT
# ===========================================================================

def employee_confirm_completion(trip_id: str, user_id: str) -> dict:
    """
    Employee confirms they have received the service/reached the destination.
    This is the final step — moves trip from ARRIVING -> COMPLETED.

    Design reference:
      "Employee confirms received -> Trip COMPLETED"
      This step closes the governance loop — the trip requester confirms
      the trip was fulfilled, creating a full audit trail.

    On success:
      - Trip moves from ARRIVING -> COMPLETED
      - completed_at timestamp is recorded
      - Vehicle and driver are released back to AVAILABLE
        (only at this point — not on arrival — because the trip
         is not truly done until the employee confirms)

    Validation:
      1. Trip must exist
      2. Trip must be ARRIVING
      3. User must be the employee who requested the trip
         (prevents someone else from closing another person's trip)
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status != TripStatus.ARRIVING:
        return {
            "success": False,
            "errors": [
                f"Trip '{trip_id}' cannot be confirmed. "
                f"Current status: {trip.status}. "
                "Trip must be in ARRIVING status for employee confirmation."
            ]
        }

    # Ensure only the employee who requested the trip can confirm it
    if trip.user_id != user_id:
        return {
            "success": False,
            "errors": [
                f"User '{user_id}' did not request this trip. "
                "Only the trip requester can confirm completion."
            ]
        }

    # Close the trip
    trip.status = TripStatus.COMPLETED
    trip.completed_at = datetime.now()

    # Release vehicle and driver — they are now free for new allocations
    _release_vehicle_and_driver(trip.assigned_vehicle_id, trip.assigned_driver_id)

    return {
        "success": True,
        "trip_id": trip_id,
        "status": TripStatus.COMPLETED,
        "completed_at": trip.completed_at,
        "message": "Trip completed successfully. Vehicle and driver are now available.",
    }


# ===========================================================================
# UTILITY — GET LIVE TRIP STATUS
# ===========================================================================

def get_trip_status(trip_id: str) -> dict:
    """
    Returns the current status and live position of a trip.
    Used by the Fleet Manager dashboard and employee tracking view.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    return {
        "success": True,
        "trip_id": trip_id,
        "status": trip.status,
        "assigned_vehicle_id": trip.assigned_vehicle_id,
        "assigned_driver_id": trip.assigned_driver_id,
        "current_latitude": trip.current_latitude,
        "current_longitude": trip.current_longitude,
        "gps_points_recorded": len(trip.gps_track),
        "started_at": trip.started_at,
        "arrived_at": trip.arrived_at,
        "completed_at": trip.completed_at,
    }