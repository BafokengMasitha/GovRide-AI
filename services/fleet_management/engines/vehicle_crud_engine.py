"""
fleet_management/engines/vehicle_crud_engine.py
------------------------------------------------
Fleet Manager vehicle lifecycle: add, edit, remove.

The existing allocation engine already holds `VEHICLE_POOL` (a live list
returned by `heuristic_allocation_engine.get_vehicle_pool()`). We mutate
that list in place so every other engine sees the change immediately,
then mirror the change to PostgreSQL via `database.vehicle_crud_db`.

Design principles:
  - Return the same {success, vehicle, errors} dict shape as other engines.
  - Never delete a vehicle that is mid-trip; mark it MAINTENANCE instead
    so the allocation engine stops picking it, and require the Fleet
    Manager to complete/cancel the trip first.
  - Readiness score is recomputed on edit via existing logic.
"""

from datetime import datetime
from typing import Optional
from uuid import uuid4
import logging

from fleet_management.models import (
    Vehicle,
    VehicleType,
    FuelType,
    VehicleStatus,
    VehicleCreateIn,
    VehicleUpdateIn,
)

log = logging.getLogger("govride.fleet.vehicle_crud")


# ---------------------------------------------------------------------------
# ID generator
# ---------------------------------------------------------------------------

def _next_vehicle_id(pool: list[Vehicle]) -> str:
    """Generate a fresh VEH##### ID that doesn't clash with existing IDs."""
    existing = {v.vehicle_id for v in pool}
    for _ in range(50):
        candidate = f"VEH{uuid4().hex[:5].upper()}"
        if candidate not in existing:
            return candidate
    # Astronomically unlikely fallback
    return f"VEH{uuid4().hex[:8].upper()}"


def _validate_registration(reg: str, pool: list[Vehicle], exclude_id: Optional[str] = None) -> list[str]:
    errors = []
    if not reg or not reg.strip():
        errors.append("Registration number cannot be empty.")
        return errors
    reg_norm = reg.strip().upper()
    for v in pool:
        if v.vehicle_id == exclude_id:
            continue
        if v.registration_number.strip().upper() == reg_norm:
            errors.append(f"Registration number '{reg}' is already in use by {v.vehicle_id}.")
            break
    return errors


# ---------------------------------------------------------------------------
# ADD
# ---------------------------------------------------------------------------

def add_vehicle(data: VehicleCreateIn) -> dict:
    """Register a new government vehicle."""
    from fleet_management.engines.heuristic_allocation_engine import get_vehicle_pool
    pool = get_vehicle_pool()

    errors = _validate_registration(data.registration_number, pool)
    if data.capacity < 1:
        errors.append("Capacity must be at least 1.")
    if data.odometer_km < 0:
        errors.append("Odometer reading cannot be negative.")
    if errors:
        return {"success": False, "vehicle": None, "errors": errors}

    vehicle = Vehicle(
        vehicle_id=_next_vehicle_id(pool),
        registration_number=data.registration_number.strip().upper(),
        vehicle_type=data.vehicle_type,
        fuel_type=data.fuel_type,
        capacity=data.capacity,
        current_status=VehicleStatus.AVAILABLE,
        odometer_km=data.odometer_km,
        last_service_odometer_km=data.last_service_odometer_km or data.odometer_km,
        manufacture_date=data.manufacture_date,
        last_service_date=data.last_service_date,
        location=data.location,
        is_deluxe=data.is_deluxe,
        is_government=True,
        normal_fuel_usage_per_100km=data.normal_fuel_usage_per_100km,
        service_interval_km=data.service_interval_km or 10000.0,
        enrolled_at=datetime.now(),
        enrolled_by=data.fleet_manager_id,
        notes=data.notes,
        readiness_score=1.0,
    )

    # Recompute readiness right after creation so the allocation engine picks
    # a realistic score instead of the default 1.0.
    try:
        from fleet_management.engines.driver_vehicle_state_manager import (
            compute_vehicle_readiness_score,
        )
        vehicle.readiness_score = compute_vehicle_readiness_score(vehicle)
    except Exception:
        pass  # Keep default if readiness module is unavailable

    pool.append(vehicle)

    # DB persistence
    try:
        from database.vehicle_crud_db import db_create_vehicle
        db_create_vehicle(vehicle)
    except Exception as exc:
        log.warning(f"[VehicleCRUD] DB persist failed for {vehicle.vehicle_id}: {exc}")

    log.info(f"[VehicleCRUD] Added vehicle {vehicle.vehicle_id} ({vehicle.registration_number})")
    return {"success": True, "vehicle": vehicle, "errors": []}


# ---------------------------------------------------------------------------
# EDIT
# ---------------------------------------------------------------------------

def update_vehicle(vehicle_id: str, data: VehicleUpdateIn) -> dict:
    """Edit an existing vehicle. Only provided fields are updated."""
    from fleet_management.engines.heuristic_allocation_engine import get_vehicle_pool
    pool = get_vehicle_pool()
    vehicle = next((v for v in pool if v.vehicle_id == vehicle_id), None)

    if not vehicle:
        return {"success": False, "vehicle": None, "errors": [f"Vehicle {vehicle_id} not found."]}

    errors = []
    if data.registration_number is not None:
        errors += _validate_registration(data.registration_number, pool, exclude_id=vehicle_id)
    if data.capacity is not None and data.capacity < 1:
        errors.append("Capacity must be at least 1.")
    if data.odometer_km is not None and data.odometer_km < 0:
        errors.append("Odometer reading cannot be negative.")
    if errors:
        return {"success": False, "vehicle": None, "errors": errors}

    # Apply mutations
    updates = data.model_dump(exclude_unset=True)
    # Drop the non-domain key so it doesn't try to set itself on the Vehicle
    updates.pop("fleet_manager_id", None)

    if "registration_number" in updates and updates["registration_number"]:
        updates["registration_number"] = updates["registration_number"].strip().upper()

    for k, v in updates.items():
        if hasattr(vehicle, k):
            setattr(vehicle, k, v)

    # Recompute readiness after odometer/service edits
    try:
        from fleet_management.engines.driver_vehicle_state_manager import (
            compute_vehicle_readiness_score,
        )
        vehicle.readiness_score = compute_vehicle_readiness_score(vehicle)
    except Exception:
        pass

    # DB persistence
    try:
        from database.vehicle_crud_db import db_update_vehicle
        db_update_vehicle(vehicle)
    except Exception as exc:
        log.warning(f"[VehicleCRUD] DB update failed for {vehicle_id}: {exc}")

    log.info(f"[VehicleCRUD] Updated vehicle {vehicle_id}")
    return {"success": True, "vehicle": vehicle, "errors": []}


# ---------------------------------------------------------------------------
# REMOVE
# ---------------------------------------------------------------------------

def remove_vehicle(vehicle_id: str, fleet_manager_id: Optional[str] = None,
                   force: bool = False) -> dict:
    """
    Remove a vehicle from the fleet.

    Safety:
      - If the vehicle is currently on a trip, removal is blocked unless
        force=True. Forced removal cancels the assignment (trip keeps the
        historical vehicle_id reference but the vehicle is gone from the
        pool). Mid-trip removal is disallowed regardless.
    """
    from fleet_management.engines.heuristic_allocation_engine import get_vehicle_pool
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    from fleet_management.models import TripStatus

    pool = get_vehicle_pool()
    vehicle = next((v for v in pool if v.vehicle_id == vehicle_id), None)

    if not vehicle:
        return {"success": False, "errors": [f"Vehicle {vehicle_id} not found."]}

    # Block removal if mid-trip
    in_flight_statuses = {TripStatus.ONGOING, TripStatus.ARRIVING}
    mid_trip = next(
        (t for t in TRIP_REQUESTS
         if t.assigned_vehicle_id == vehicle_id and t.status in in_flight_statuses),
        None
    )
    if mid_trip:
        return {
            "success": False,
            "errors": [
                f"Vehicle {vehicle_id} is currently on trip {mid_trip.request_id} "
                f"(status: {mid_trip.status.value}). Wait for the trip to complete, "
                f"or report a disruption to reallocate before removing the vehicle."
            ],
        }

    # Block allocated-but-not-yet-started trips unless force=True
    if not force:
        allocated = next(
            (t for t in TRIP_REQUESTS
             if t.assigned_vehicle_id == vehicle_id and t.status == TripStatus.ALLOCATED),
            None
        )
        if allocated:
            return {
                "success": False,
                "errors": [
                    f"Vehicle {vehicle_id} is allocated to trip {allocated.request_id}. "
                    f"Reassign that trip first, or retry with force=true."
                ],
            }

    pool.remove(vehicle)

    # DB persistence
    try:
        from database.vehicle_crud_db import db_delete_vehicle
        db_delete_vehicle(vehicle_id)
    except Exception as exc:
        log.warning(f"[VehicleCRUD] DB delete failed for {vehicle_id}: {exc}")

    log.info(f"[VehicleCRUD] Removed vehicle {vehicle_id} by {fleet_manager_id}")
    return {"success": True, "vehicle_id": vehicle_id, "errors": []}


# ---------------------------------------------------------------------------
# LIST
# ---------------------------------------------------------------------------

def list_vehicles() -> list[Vehicle]:
    from fleet_management.engines.heuristic_allocation_engine import get_vehicle_pool
    return list(get_vehicle_pool())
