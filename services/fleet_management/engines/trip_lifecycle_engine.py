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

from datetime import datetime, timezone
from typing import Optional

from fleet_management.models import (
    TripStatus,
    VehicleStatus,
    DriverStatus,
)
from fleet_management.engines.trip_request_processor import get_trip
from fleet_management.engines.notification_helper import notify

import logging
logger = logging.getLogger(__name__)
from fleet_management.engines.token_generator_engine import consume_token
from fleet_management.engines.heuristic_allocation_engine import (
    get_vehicle_pool as _get_vp,
    get_driver_pool as _get_dp,
)


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================


# ---------------------------------------------------------------------------
# DB sync helper — silently writes state changes back to PostgreSQL
# ---------------------------------------------------------------------------
def _db_sync_trip(trip) -> None:
    try:
        from database.db_loaders import persist_trip
        persist_trip(trip)
    except Exception as exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] persist_trip failed: {exc}")

def _db_sync_vehicle(vehicle_id: str, status) -> None:
    try:
        from database.db_loaders import sync_vehicle_status
        sync_vehicle_status(vehicle_id, status)
    except Exception as exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] sync_vehicle_status failed: {exc}")

def _db_sync_driver(driver_id: str, status, vehicle_id=None) -> None:
    try:
        from database.db_loaders import sync_driver_status
        sync_driver_status(driver_id, status, vehicle_id)
    except Exception as exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[Fleet] sync_driver_status failed: {exc}")


def _get_vehicle(vehicle_id: str):
    return next((v for v in _get_vp() if v.vehicle_id == vehicle_id), None)


def _get_driver(driver_id: str):
    return next((d for d in _get_dp() if d.driver_id == driver_id), None)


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
            _db_sync_vehicle(vehicle.vehicle_id, VehicleStatus.AVAILABLE)

    if driver_id:
        driver = _get_driver(driver_id)
        if driver:
            driver.status = DriverStatus.AVAILABLE
            driver.current_vehicle_id = None
            _db_sync_driver(driver.driver_id, DriverStatus.AVAILABLE, None)


# ===========================================================================
# STEP 1 — DRIVER AUTHENTICATES & STARTS TRIP
# ===========================================================================

def start_trip(trip_id: str, token_value: str, start_km: Optional[float] = None) -> dict:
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

    # For standby trips — validate using confirmation code instead of token
    is_standby = (
        trip.assigned_vehicle_id and
        str(trip.assigned_vehicle_id).startswith("STANDBY-")
    )

    token_result = consume_token(trip_id, token_value)
    if not token_result["success"]:
        return {"success": False, "errors": token_result["errors"]}

    # Move trip to ONGOING
    if start_km is None or start_km <= 0:
        return {
            "success": False,
            "errors": ["Odometer reading at trip start (start_km) is required."]
        }

    trip.status = TripStatus.ONGOING
    _db_sync_trip(trip)
    trip.started_at = datetime.now(tz=timezone.utc)
    trip.start_km = start_km

    notify(
        recipient_id = trip.user_id,
        message_type = "trip_started",
        message      = f"Your trip to {trip.destination} has started. "
                       f"Driver: {trip.assigned_driver_id} is on the way.",
        trip_id      = trip.request_id,
    )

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

    # Also update the assigned vehicle's position so the live map
    # shows the vehicle at its real GPS location instead of Maseru
    if trip.assigned_vehicle_id:
        from fleet_management.engines.heuristic_allocation_engine import get_vehicle_pool as _get_vp
        vehicle = next((v for v in _get_vp() if v.vehicle_id == trip.assigned_vehicle_id), None)
        if vehicle:
            vehicle.current_latitude  = latitude
            vehicle.current_longitude = longitude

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

def driver_mark_arrived(trip_id: str, driver_id: str, end_km: Optional[float] = None) -> dict:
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
    is_standby = trip.assigned_driver_id and str(trip.assigned_driver_id).startswith("STANDBY-")
    if not is_standby and trip.assigned_driver_id != driver_id:
        return {
            "success": False,
            "errors": [
                f"Driver '{driver_id}' is not assigned to trip '{trip_id}'. "
                "Only the assigned driver can mark arrival."
            ]
        }

    if end_km is None or end_km <= 0:
        return {
            "success": False,
            "errors": ["Odometer reading at destination (end_km) is required."]
        }
    if trip.start_km and end_km <= trip.start_km:
        return {
            "success": False,
            "errors": [
                f"end_km ({end_km}) must be greater than start_km ({trip.start_km}). "
                "Check your odometer readings."
            ]
        }

    trip.status = TripStatus.ARRIVING
    _db_sync_trip(trip)
    trip.arrived_at = datetime.now(tz=timezone.utc)
    trip.end_km = end_km

    notify(
        recipient_id = trip.user_id,
        message_type = "trip_arrived",
        message      = f"Your driver has arrived at {trip.destination}. "
                       f"Please confirm receipt to complete the trip.",
        trip_id      = trip.request_id,
    )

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

    # Return trip logic — if this is a return trip, hold vehicle/driver
    # and wait for the employee to trigger the return leg
    if trip.is_return_trip and trip.return_status is None:
        trip.return_status = "waiting_return"
        # Keep vehicle and driver ON_TRIP — do NOT release yet
        notify(
            recipient_id = trip.user_id,
            message_type = "trip_completed",
            message      = (
                f"You have arrived at {trip.destination}. "
                f"Your vehicle and driver are held for your return journey. "
                f"Click 'Start Return' when you are ready to go back."
            ),
            trip_id = trip.request_id,
        )
        if trip.assigned_driver_id:
            notify(
                recipient_id = trip.assigned_driver_id,
                message_type = "general",
                message      = (
                    f"Trip to {trip.destination} confirmed by employee. "
                    f"You are on standby for the return journey. Wait for the employee."
                ),
                trip_id = trip.request_id,
            )
        return {
            "success":       True,
            "trip_id":       trip_id,
            "status":        trip.status.value,
            "return_status": trip.return_status,
            "message":       "Arrival confirmed. Vehicle and driver held for return journey.",
            "billing":       None,
        }

    # Close the trip
    trip.status = TripStatus.COMPLETED
    _db_sync_trip(trip)
    trip.completed_at = datetime.now(tz=timezone.utc)

    # Release vehicle and driver — they are now free for new allocations
    _release_vehicle_and_driver(trip.assigned_vehicle_id, trip.assigned_driver_id)

    # Run the fuel anomaly check now that odometer + fuel data are in.
    # Lazy-imported to avoid pulling pandas at module load. Safe to fail —
    # we never want a fuel-stat issue to block trip closure.
    try:
        from fleet_management.engines.fuel_anomaly_engine import flag_anomaly
        flag_anomaly(trip)
    except Exception as exc:
        import logging
        logging.getLogger("govride.fuel_anomaly").warning(
            f"[fuel_anomaly] check skipped for {trip.request_id}: {exc}"
        )

    # Trigger auto-allocation for any approved trips waiting for resources
    _try_allocate_pending_trips()

    # Trigger deluxe reallocation — if a Cat A trip is waiting and a B/C trip
    # is holding the deluxe vehicle, bump the B/C trip
    _try_reallocate_deluxe_for_cat_a()

    notify(
        recipient_id = trip.user_id,
        message_type = "trip_completed",
        message      = f"Trip to {trip.destination} completed. Thank you.",
        trip_id      = trip.request_id,
    )
    if trip.assigned_driver_id:
        notify(
            recipient_id = trip.assigned_driver_id,
            message_type = "trip_completed",
            message      = f"Trip to {trip.destination} has been completed and confirmed. "
                           f"You are now available for new assignments.",
            trip_id      = trip.request_id,
        )
    # Notify the admin manager who approved the trip
    if trip.approved_by and not trip.approved_by.startswith("AUTO:"):
        notify(
            recipient_id = trip.approved_by,
            message_type = "trip_completed",
            message      = f"Trip {trip.request_id} to {trip.destination} "
                           f"has been completed successfully.",
            trip_id      = trip.request_id,
        )

    # Update vehicle odometer from end_km if available
    if trip.end_km and trip.assigned_vehicle_id:
        vehicle = _get_vehicle(trip.assigned_vehicle_id)
        if vehicle and trip.end_km > vehicle.odometer_km:
            vehicle.odometer_km = trip.end_km

    # Update driver hours — calculate from trip start/end timestamps
    if trip.assigned_driver_id and trip.started_at and trip.completed_at:
        try:
            from fleet_management.engines.driver_vehicle_state_manager import update_driver_hours
            duration_hours = (
                trip.completed_at - trip.started_at
            ).total_seconds() / 3600
            duration_hours = max(0.25, min(12.0, round(duration_hours, 2)))
            update_driver_hours(trip.assigned_driver_id, duration_hours)
            logger.info(
                f"[LifecycleEngine] Driver {trip.assigned_driver_id} "
                f"hours updated +{duration_hours:.2f}h"
            )
        except Exception as e:
            logger.warning(f"[LifecycleEngine] Driver hours update failed: {e}")

    # Check vehicle maintenance after odometer update
    if trip.assigned_vehicle_id:
        try:
            from maintenance_service.engines.mileage_monitoring_engine import check_vehicle_after_trip
            check_vehicle_after_trip(trip.assigned_vehicle_id)
        except Exception as e:
            logger.warning(f"[LifecycleEngine] Maintenance check failed: {e}")

    # Check driver hours after trip
    if trip.assigned_driver_id:
        try:
            from maintenance_service.engines.mileage_monitoring_engine import check_driver_after_trip
            check_driver_after_trip(trip.assigned_driver_id)
        except Exception as e:
            logger.warning(f"[LifecycleEngine] Driver hours check failed: {e}")

    # Auto-trigger billing now that trip is confirmed complete
    billing_result = _auto_bill_trip(trip)

    return {
        "success": True,
        "trip_id": trip_id,
        "status": TripStatus.COMPLETED,
        "completed_at": trip.completed_at,
        "billing": billing_result,
        "message": "Trip completed successfully. Vehicle and driver are now available.",
    }


# ===========================================================================
# BILLING — AUTO-TRIGGER ON COMPLETION
# ===========================================================================

def _try_allocate_pending_trips() -> None:
    """
    Scans for APPROVED trips waiting for resources and attempts allocation.
    Called whenever a vehicle or driver becomes available (trip completion,
    disruption resolution, maintenance task completed).
    """
    try:
        from fleet_management.engines.heuristic_allocation_engine import (
            auto_allocate, get_fleet_managers
        )
        from fleet_management.engines.trip_request_processor import TRIP_REQUESTS

        approved_trips = sorted(
            [t for t in TRIP_REQUESTS if t.status == TripStatus.APPROVED],
            key=lambda t: t.priority_score or 0.0,
            reverse=True,
        )

        for trip in approved_trips:
            try:
                result = auto_allocate(trip)
                if result.get("success"):
                    logger.info(
                        f"[LifecycleEngine] Auto-allocated pending trip "
                        f"{trip.request_id} after resource freed."
                    )
                    notify(
                        recipient_id = trip.user_id,
                        message_type = "trip_allocated",
                        message      = (
                            f"Your trip to {trip.destination} has been allocated. "
                            f"Vehicle: {result.get('vehicle_id','—')} | "
                            f"Driver: {result.get('driver_name','—')}."
                        ),
                        trip_id = trip.request_id,
                    )
                else:
                    _try_escalate_to_standby(trip)
                    break
            except Exception as e:
                logger.warning(
                    f"[LifecycleEngine] Auto-alloc failed for "
                    f"{trip.request_id}: {e}"
                )
    except Exception as e:
        logger.warning(f"[LifecycleEngine] _try_allocate_pending_trips failed: {e}")


def _try_reallocate_deluxe_for_cat_a() -> None:
    """
    If a Category A employee has an APPROVED trip waiting and a B/C employee
    is holding the deluxe vehicle in ALLOCATED status, bump the B/C trip back
    to APPROVED and give the deluxe to the Cat A employee.
    """
    try:
        from fleet_management.engines.heuristic_allocation_engine import (
            VEHICLE_POOL, _get_requestor_category, auto_allocate
        )
        from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
        from fleet_management.models import TripStatus

        deluxe_ids = {v.vehicle_id for v in _get_vp() if v.is_deluxe}

        cat_a_waiting = [
            t for t in TRIP_REQUESTS
            if t.status == TripStatus.APPROVED
            and (lambda c: c is not None and c.value == "A")(_get_requestor_category(t.user_id))
        ]

        if not cat_a_waiting:
            return

        bc_on_deluxe = [
            t for t in TRIP_REQUESTS
            if t.status == TripStatus.ALLOCATED
            and t.assigned_vehicle_id in deluxe_ids
            and (lambda c: c is None or c.value != "A")(_get_requestor_category(t.user_id))
        ]

        if not bc_on_deluxe:
            return

        victim = sorted(bc_on_deluxe, key=lambda t: t.priority_score or 0.0)[0]
        victim_vehicle_id = victim.assigned_vehicle_id
        victim_driver_id  = victim.assigned_driver_id

        from fleet_management.engines.allocation_utils import release_current_allocation
        from fleet_management.engines.heuristic_allocation_engine import get_vehicle_pool as _get_vpool, get_driver_pool as _get_dpool
        release_current_allocation(victim, _get_vpool(), _get_dpool())
        victim.status             = TripStatus.APPROVED
        victim.assigned_vehicle_id = None
        victim.assigned_driver_id  = None

        notify(
            recipient_id = victim.user_id,
            message_type = "general",
            message      = (
                f"Your trip {victim.request_id} to {victim.destination} has been "
                f"rescheduled — the vehicle has been reassigned to a higher-priority "
                f"official. A replacement vehicle will be allocated shortly."
            ),
            trip_id = victim.request_id,
        )

        cat_a_trip = sorted(cat_a_waiting, key=lambda t: t.priority_score or 0.0, reverse=True)[0]
        result = auto_allocate(cat_a_trip)
        if result.get("success"):
            logger.info(
                f"[LifecycleEngine] Deluxe vehicle reassigned from "
                f"{victim.request_id} (B/C) to {cat_a_trip.request_id} (Cat A)."
            )
            notify(
                recipient_id = cat_a_trip.user_id,
                message_type = "trip_allocated",
                message      = (
                    f"Your trip to {cat_a_trip.destination} has been allocated "
                    f"a ministerial vehicle."
                ),
                trip_id = cat_a_trip.request_id,
            )

        _try_escalate_to_standby(victim)

    except Exception as e:
        logger.warning(f"[LifecycleEngine] _try_reallocate_deluxe_for_cat_a failed: {e}")


def _try_escalate_to_standby(trip) -> None:
    """
    Called when a trip cannot be allocated due to no available government resources.
    Automatically escalates to the standby provider market.
    """
    try:
        from fleet_management.engines.standby_market_engine import STANDBY_REQUESTS
        already_sent = any(
            r["trip_id"] == trip.request_id and r["status"] in ("pending", "accepted")
            for r in STANDBY_REQUESTS.values()
        )
        if already_sent:
            logger.info(f"[LifecycleEngine] Standby already requested for {trip.request_id} — skipping.")
            return

        from fleet_management.engines.dynamic_reallocation_engine import escalate_to_standby
        pickup_lat = trip.current_latitude  or -29.3167
        pickup_lon = trip.current_longitude or 27.4833
        result = escalate_to_standby(trip.request_id, pickup_lat, pickup_lon)
        if result.get("success"):
            logger.info(
                f"[LifecycleEngine] Escalated trip {trip.request_id} "
                f"to standby market — no government resources available."
            )
            notify(
                recipient_id = trip.user_id,
                message_type = "general",
                message      = (
                    f"No government vehicles are currently available for your trip to "
                    f"{trip.destination}. A private standby provider has been contacted."
                ),
                trip_id = trip.request_id,
            )
    except Exception as e:
        logger.warning(f"[LifecycleEngine] Standby escalation failed: {e}")


def start_return_trip(trip_id: str, user_id: str) -> dict:
    """
    Employee triggers the return leg of a return trip.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if not trip.is_return_trip:
        return {"success": False, "errors": ["This is not a return trip."]}

    if trip.return_status != "waiting_return":
        return {
            "success": False,
            "errors": [
                f"Return trip cannot be started. "
                f"Current return status: {trip.return_status or 'none'}."
            ]
        }

    if trip.user_id != user_id:
        return {"success": False, "errors": ["Only the trip requester can start the return."]}

    trip.return_status = "returning"
    trip.status        = TripStatus.ONGOING

    notify(
        recipient_id = trip.user_id,
        message_type = "general",
        message      = f"Return journey started. Driver is taking you back.",
        trip_id      = trip.request_id,
    )
    if trip.assigned_driver_id:
        notify(
            recipient_id = trip.assigned_driver_id,
            message_type = "general",
            message      = f"Return journey for trip {trip_id} has started.",
            trip_id      = trip.request_id,
        )

    return {
        "success":       True,
        "trip_id":       trip_id,
        "return_status": "returning",
        "message":       "Return journey started. Driver is taking you back.",
    }


def _get_ministry_for_user(user_id: str) -> str:
    """
    Looks up the ministry_id for a given user_id.
    Tries in-memory EMPLOYEES pool first, then falls back to DB.
    Returns 'M001' as last resort to avoid blocking billing.
    """
    # Try in-memory pool first
    try:
        from fleet_management.engines.trip_request_processor import EMPLOYEES
        emp = next((e for e in EMPLOYEES if e.user_id == user_id), None)
        if emp and emp.ministry_id:
            return emp.ministry_id
    except Exception:
        pass

    # DB fallback
    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            row = db.query(DbUser.ministry_id).filter(DbUser.user_id == user_id).first()
            if row and row.ministry_id:
                return row.ministry_id
        finally:
            db.close()
    except Exception:
        pass

    return "M001"


def _get_admin_for_ministry(ministry_id: str) -> Optional[str]:
    """
    Returns a user_id for an admin manager in the given ministry.
    Tries in-memory ADMIN_MANAGERS pool first, then falls back to DB.
    """
    try:
        from fleet_management.engines.heuristic_allocation_engine import get_admin_managers
        admin = next(
            (a for a in get_admin_managers() if a.ministry_id == ministry_id), None
        )
        if admin:
            return admin.user_id
    except Exception:
        pass

    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            row = db.query(DbUser.user_id).filter(
                DbUser.ministry_id == ministry_id,
                DbUser.role == "admin_manager",
                DbUser.is_active == True,
            ).first()
            if row:
                return row.user_id
        finally:
            db.close()
    except Exception:
        pass

    return None


def _auto_bill_trip(trip) -> dict:
    """
    Automatically processes billing when employee confirms trip completion.

    Distance method:
      - Odometer (primary): uses start_km/end_km entered by driver
      - District estimate (fallback): if odometer not available
    """
    try:
        from billing_service.models import BillingProcessRequest
        from billing_service.engines.trip_billing_processor import process_trip_billing
        from billing_service.engines.cost_calculation_engine import calculate_trip_cost
        from billing_service.engines.billing_record_manager import (
            create_billing_record, check_budget_warning
        )
        from fleet_management.engines.heuristic_allocation_engine import get_vehicle_pool as _get_vehicle_pool

        # Get vehicle type from fleet pool
        vehicle = next(
            (v for v in _get_vehicle_pool() if v.vehicle_id == trip.assigned_vehicle_id),
            None
        )
        vehicle_type = getattr(getattr(vehicle, "vehicle_type", None), "value", None) or "sedan"

        # Determine if private provider
        is_private_provider = bool(
            trip.allocated_by and (
                trip.allocated_by.startswith("PROVIDER:") or
                trip.allocated_by == "standby-accepted"
            )
        )

        # FIX: use dedicated helper instead of non-existent get_employee_pool
        ministry_id = _get_ministry_for_user(trip.user_id)

        # Build billing request
        request = BillingProcessRequest(
            trip_id              = trip.request_id,
            ministry_id          = ministry_id,
            vehicle_id           = trip.assigned_vehicle_id or "",
            vehicle_type         = vehicle_type,
            driver_id            = trip.assigned_driver_id,
            start_km             = trip.start_km,
            end_km               = trip.end_km,
            is_private_provider  = is_private_provider,
            pickup_district      = trip.pickup_district,
            destination_district = trip.destination_district,
        )

        # Run billing pipeline
        processor = process_trip_billing(request)
        if not processor["valid"]:
            return {"success": False, "errors": processor["errors"]}

        # Deluxe billing — Category A employees on deluxe vehicles pay 1.5× standard rate
        deluxe_multiplier = 1.5 if getattr(trip, "used_deluxe_vehicle", False) else 1.0

        cost = calculate_trip_cost(
            vehicle_type        = processor["vehicle_type"],
            distance_km         = processor["distance_km"],
            is_private_provider = is_private_provider,
            deluxe_multiplier   = deluxe_multiplier,
        )

        record = create_billing_record(
            request             = request,
            distance_km         = processor["distance_km"],
            distance_method     = processor["distance_method"],
            rate_per_km         = cost["rate_per_km"],
            trip_cost_lsl       = cost["trip_cost_lsl"],
            category            = cost["category"],
            provider_payout_lsl = cost["provider_payout_lsl"],
            is_deluxe           = getattr(trip, "used_deluxe_vehicle", False),
        )
        record.employee_id = trip.user_id

        method_note = (
            "odometer" if processor["distance_method"].value == "odometer"
            else "district estimate"
        )

        # Determine admin to notify
        # For regular trips: use approved_by field
        # For routine trips (approved_by = "AUTO:..."): look up admin by ministry
        admin_to_notify = None
        if trip.approved_by and not trip.approved_by.startswith("AUTO:"):
            admin_to_notify = trip.approved_by
        else:
            # FIX: use dedicated helper instead of non-existent get_employee_pool
            admin_to_notify = _get_admin_for_ministry(ministry_id)

        if admin_to_notify:
            notify(
                recipient_id = admin_to_notify,
                message_type = "trip_completed",
                message      = (
                    f"Bill {record.billing_id} generated for trip {trip.request_id} "
                    f"to {trip.destination}. "
                    f"Distance: {processor['distance_km']} km ({method_note}). "
                    f"Total: M{cost['trip_cost_lsl']:.2f}. "
                    f"Download from Spending & Budget."
                ),
                trip_id = trip.request_id,
            )

        # Budget warning — notify admin if over 80% utilisation
        budget_check = check_budget_warning(ministry_id)
        if budget_check["warning"] and admin_to_notify:
            pct = round(budget_check["utilisation"] * 100, 1)
            notify(
                recipient_id = admin_to_notify,
                message_type = "general",
                message      = (
                    f"Budget alert: Ministry {ministry_id} has used "
                    f"{pct}% of transport budget "
                    f"(M{budget_check['spent_lsl']:.2f} of M{budget_check['budget_lsl']:.2f})."
                ),
                trip_id = trip.request_id,
            )

        return {
            "success":         True,
            "billing_id":      record.billing_id,
            "distance_km":     processor["distance_km"],
            "distance_method": processor["distance_method"].value,
            "trip_cost_lsl":   cost["trip_cost_lsl"],
        }

    except Exception as e:
        import logging, traceback
        logging.getLogger(__name__).error(f"[AutoBilling] Failed for {trip.request_id}: {e}")
        print(f"[AutoBilling ERROR] {trip.request_id}: {type(e).__name__}: {e}", flush=True)
        print(traceback.format_exc(), flush=True)
        return {"success": False, "errors": [str(e)]}


# ===========================================================================
# UTILITY — GET LIVE TRIP STATUS
# ===========================================================================

def get_trip_status(trip_id: str) -> dict:
    """
    Returns the current status and live position of a trip.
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