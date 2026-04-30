"""
fleet_management/engines/allocation_utils.py
---------------------------------------------
Shared allocation utility functions used by multiple engines.

Design note:
  These functions were originally private helpers inside
  heuristic_allocation_engine.py but are needed by both the
  heuristic allocation engine and the dynamic reallocation engine.
  Extracting them here keeps each engine clean and avoids importing
  private functions (underscore-prefixed) across module boundaries.

Functions:
  select_best_vehicle        -- heuristic vehicle selection from pool
  select_best_driver         -- heuristic driver selection from pool
  commit_allocation          -- writes allocation onto trip, locks vehicle/driver
  release_current_allocation -- frees vehicle and driver from a trip
"""

from datetime import datetime
from typing import Optional

from fleet_management.models import (
    TripRequest,
    TripStatus,
    Vehicle,
    VehicleStatus,
    Driver,
    DriverStatus,
    VEHICLE_HINT_MAP,
    VehicleType,
)


def select_best_vehicle(
    trip: TripRequest,
    vehicle_pool: list[Vehicle],
) -> Optional[Vehicle]:
    """
    Picks the most suitable available vehicle using heuristic rules.

    Rules applied in order:
      1. Vehicle must be AVAILABLE
      2. Vehicle type must match the terrain vehicle_hint from GIS
      3. Vehicle capacity must cover the number of passengers
      4. Deluxe rule: only Category A employees get deluxe vehicles
      5. Highest readiness_score wins among remaining candidates
    """
    hint = trip.vehicle_hint or "sedan_ok"
    acceptable_types = VEHICLE_HINT_MAP.get(hint, [t.value for t in VehicleType])

    if not acceptable_types:
        return None

    candidates = [
        v for v in vehicle_pool
        if v.current_status == VehicleStatus.AVAILABLE
        and v.vehicle_type.value in acceptable_types
        and v.capacity >= trip.passengers
    ]

    if not candidates:
        return None

    # Deluxe rule — same logic as heuristic_allocation_engine
    try:
        from fleet_management.engines.heuristic_allocation_engine import _get_requestor_category
        category = _get_requestor_category(trip.user_id)
    except Exception:
        category = None

    if category and category.value == "A":
        # Category A: prefer deluxe, fall back to standard
        deluxe = [v for v in candidates if v.is_deluxe]
        if deluxe:
            trip.used_deluxe_vehicle = True
            return max(deluxe, key=lambda v: v.readiness_score)
        standard = [v for v in candidates if not v.is_deluxe]
        trip.used_deluxe_vehicle = False
        return max(standard, key=lambda v: v.readiness_score) if standard else None
    else:
        # Category B/C — strictly no deluxe
        standard = [v for v in candidates if not v.is_deluxe]
        trip.used_deluxe_vehicle = False
        return max(standard, key=lambda v: v.readiness_score) if standard else None


def select_best_driver(driver_pool: list[Driver]) -> Optional[Driver]:
    """
    Picks the best available driver using heuristic rules.

    Rules applied in order:
      1. Driver must be AVAILABLE
      2. Fewest hours_driven_this_period wins (wellbeing rule)
    """
    candidates = [d for d in driver_pool if d.status == DriverStatus.AVAILABLE]
    if not candidates:
        return None
    return min(candidates, key=lambda d: d.hours_driven_this_period)


def commit_allocation(
    trip: TripRequest,
    vehicle: Vehicle,
    driver: Driver,
    allocated_by: str,
) -> None:
    """
    Writes allocation onto the trip and locks the vehicle and driver.

    This is the single point where allocation state is committed —
    both auto-allocation and fleet manager override go through here.
    This ensures vehicle/driver status is always updated consistently.
    """
    trip.assigned_vehicle_id  = vehicle.vehicle_id
    trip.assigned_driver_id   = driver.driver_id
    trip.allocated_by         = allocated_by
    trip.allocated_at         = datetime.now()
    trip.status               = TripStatus.ALLOCATED

    vehicle.current_status    = VehicleStatus.ON_TRIP
    driver.status             = DriverStatus.ON_TRIP
    driver.current_vehicle_id = vehicle.vehicle_id


def release_current_allocation(
    trip: TripRequest,
    vehicle_pool: list[Vehicle],
    driver_pool: list[Driver],
) -> None:
    """
    Frees the currently allocated vehicle and driver back to AVAILABLE.

    Must be called before committing a new allocation to prevent
    previously assigned resources from remaining locked as ON_TRIP
    even though they are no longer assigned to the trip.
    """
    if trip.assigned_vehicle_id:
        prev_vehicle = next(
            (v for v in vehicle_pool if v.vehicle_id == trip.assigned_vehicle_id),
            None
        )
        if prev_vehicle:
            prev_vehicle.current_status = VehicleStatus.AVAILABLE

    if trip.assigned_driver_id:
        prev_driver = next(
            (d for d in driver_pool if d.driver_id == trip.assigned_driver_id),
            None
        )
        if prev_driver:
            prev_driver.status             = DriverStatus.AVAILABLE
            prev_driver.current_vehicle_id = None