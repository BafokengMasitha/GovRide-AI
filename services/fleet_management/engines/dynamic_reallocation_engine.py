"""
fleet_management/engines/dynamic_reallocation_engine.py
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from fleet_management.models import (
    TripRequest, TripStatus, Vehicle, VehicleStatus, Driver, DriverStatus,
)
from fleet_management.engines.notification_helper import notify
from fleet_management.engines.trip_request_processor import TRIP_REQUESTS, get_trip
from fleet_management.engines.heuristic_allocation_engine import (
    get_vehicle_pool as _get_vp, get_driver_pool as _get_dp,
)
from fleet_management.engines.allocation_utils import (
    select_best_vehicle, select_best_driver, commit_allocation, release_current_allocation,
)
from fleet_management.engines.token_generator_engine import issue_token
from fleet_management.engines.standby_market_engine import escalate_to_standby

IMPROVEMENT_THRESHOLD = 0.15


class DisruptionType(str, Enum):
    VEHICLE_BREAKDOWN  = "vehicle_breakdown"
    DRIVER_EMERGENCY   = "driver_emergency"
    TRIP_CANCELLATION  = "trip_cancellation"
    EMPLOYEE_NO_SHOW   = "employee_no_show"
    ROUTE_BLOCKED      = "route_blocked"
    VEHICLE_RECALLED   = "vehicle_recalled"


class WarmStartInput:
    def __init__(
        self,
        locked_trips: list,
        pending_trips: list,
        available_vehicles: list,
        available_drivers: list,
        current_solution: dict,
        disruption_type: "DisruptionType",
        triggered_at: datetime,
    ):
        self.locked_trips       = locked_trips
        self.pending_trips      = pending_trips
        self.available_vehicles = available_vehicles
        self.available_drivers  = available_drivers
        self.current_solution   = current_solution
        self.disruption_type    = disruption_type
        self.triggered_at       = triggered_at


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _lock_in_progress_trips() -> list:
    return [t for t in TRIP_REQUESTS if t.status in [TripStatus.ONGOING, TripStatus.ARRIVING]]


def _get_pending_trips() -> list:
    return [t for t in TRIP_REQUESTS if t.status in [TripStatus.APPROVED, TripStatus.ALLOCATED]]


def _get_available_vehicles() -> list:
    return [v for v in _get_vp() if v.current_status == VehicleStatus.AVAILABLE]


def _get_available_drivers() -> list:
    return [d for d in _get_dp() if d.status == DriverStatus.AVAILABLE]


def _build_current_solution(pending_trips: list) -> dict:
    return {
        t.request_id: {"vehicle_id": t.assigned_vehicle_id, "driver_id": t.assigned_driver_id}
        for t in pending_trips
        if t.assigned_vehicle_id and t.assigned_driver_id
    }


def _compute_solution_score(trips: list) -> float:
    scores = []
    for trip in trips:
        if trip.assigned_vehicle_id:
            vehicle = next((v for v in _get_vp() if v.vehicle_id == trip.assigned_vehicle_id), None)
            if vehicle:
                scores.append(vehicle.readiness_score)
    return sum(scores) / len(scores) if scores else 0.0


def _is_significantly_better(old_score: float, new_score: float) -> bool:
    if old_score == 0.0:
        return new_score > 0.0
    return (new_score - old_score) / old_score >= IMPROVEMENT_THRESHOLD


# ===========================================================================
# OPTIMIZATION ENGINE INVOCATION
# ===========================================================================

def _invoke_optimization_engine(warm_start: WarmStartInput) -> dict:
    from fleet_management.engines.optimization_engine import solve
    return solve(warm_start, trigger="dynamic_event")


# ===========================================================================
# LAST OPTIMIZATION RESULT — Fleet Manager dashboard store
# ===========================================================================

_LAST_OPTIMIZATION_RESULT: dict = {
    "triggered_at": None,
    "trigger": None,
    "scope": None,
    "reassigned": [],
    "unchanged": [],
    "total_trips": 0,
    "score_before": 0.0,
    "score_after": 0.0,
    "improvement": 0.0,
}


# ===========================================================================
# APPLY OPTIMIZED SOLUTION
# ===========================================================================

def _apply_optimized_solution(
    solution: dict,
    pending_trips: list,
    scope: str = "both",
    trigger: str = "dynamic_event",
    old_score: float = 0.0,
    new_score: float = 0.0,
) -> None:
    """
    Applies the optimized solution scoped by disruption type.
    Regenerates tokens and notifies all affected parties.

    scope:
      "vehicles_only" — only swap vehicles, keep existing drivers
      "drivers_only"  — only swap drivers, keep existing vehicles
      "both"          — full reassignment of vehicles and drivers
    """
    global _LAST_OPTIMIZATION_RESULT

    reassigned = []
    unchanged  = []

    for trip in pending_trips:
        assignment = solution.get(trip.request_id)
        if not assignment:
            unchanged.append({
                "trip_id":    trip.request_id,
                "destination": trip.destination,
                "vehicle_id": trip.assigned_vehicle_id,
                "driver_id":  trip.assigned_driver_id,
                "reason":     "not in solution",
            })
            continue

        new_vehicle_id = assignment.get("vehicle_id")
        new_driver_id  = assignment.get("driver_id")

        vehicle_changed = (
            scope in ("vehicles_only", "both")
            and new_vehicle_id
            and trip.assigned_vehicle_id != new_vehicle_id
        )
        driver_changed = (
            scope in ("drivers_only", "both")
            and new_driver_id
            and trip.assigned_driver_id != new_driver_id
        )

        if not vehicle_changed and not driver_changed:
            unchanged.append({
                "trip_id":    trip.request_id,
                "destination": trip.destination,
                "vehicle_id": trip.assigned_vehicle_id,
                "driver_id":  trip.assigned_driver_id,
                "reason":     "no change needed",
            })
            continue

        old_vehicle_id = trip.assigned_vehicle_id
        old_driver_id  = trip.assigned_driver_id

        # Release only what we are replacing
        if vehicle_changed and not driver_changed:
            old_vehicle = next((v for v in _get_vp() if v.vehicle_id == old_vehicle_id), None)
            if old_vehicle:
                old_vehicle.current_status = VehicleStatus.AVAILABLE
        elif driver_changed and not vehicle_changed:
            old_driver = next((d for d in _get_dp() if d.driver_id == old_driver_id), None)
            if old_driver:
                old_driver.status = DriverStatus.AVAILABLE
                old_driver.current_vehicle_id = None
        else:
            release_current_allocation(trip, _get_vp(), _get_dp())

        final_vehicle_id = new_vehicle_id if vehicle_changed else old_vehicle_id
        final_driver_id  = new_driver_id  if driver_changed  else old_driver_id

        new_vehicle = next((v for v in _get_vp() if v.vehicle_id == final_vehicle_id), None)
        new_driver  = next((d for d in _get_dp() if d.driver_id == final_driver_id),  None)

        if not new_vehicle or not new_driver:
            unchanged.append({
                "trip_id":    trip.request_id,
                "destination": trip.destination,
                "vehicle_id": old_vehicle_id,
                "driver_id":  old_driver_id,
                "reason":     "replacement not found",
            })
            continue

        commit_allocation(trip, new_vehicle, new_driver, allocated_by="system-optimization")

        token_result = issue_token(trip.request_id)
        new_token_id = token_result.get("token_id")

        changes = []
        if vehicle_changed:
            changes.append(
                f"vehicle changed to {new_vehicle.registration_number} "
                f"({new_vehicle.vehicle_type.value})"
            )
        if driver_changed:
            changes.append(f"driver changed to {new_driver.name}")

        notify(
            recipient_id      = trip.user_id,
            message_type      = "trip_allocated",
            message           = (
                f"Your trip to {trip.destination} has been optimised by the system. "
                f"Changes: {', '.join(changes)}. "
                f"A new token has been issued — your previous token is no longer valid."
            ),
            trip_id = trip.request_id,
        )

        notify(
            recipient_id      = new_driver.driver_id,
            message_type      = "trip_allocated",
            message           = (
                f"You have been assigned trip {trip.request_id} to {trip.destination} "
                f"by the optimization engine. Vehicle: {new_vehicle.registration_number}."
            ),
            trip_id = trip.request_id,
        )

        if driver_changed and old_driver_id and old_driver_id != new_driver.driver_id:
            notify(
                recipient_id  = old_driver_id,
                message_type  = "general",
                message       = (
                    f"You have been released from trip {trip.request_id} to {trip.destination} "
                    f"by the optimization engine. You are now available for new assignments."
                ),
                trip_id = trip.request_id,
            )

        reassigned.append({
            "trip_id":         trip.request_id,
            "destination":     trip.destination,
            "old_vehicle_id":  old_vehicle_id,
            "new_vehicle_id":  final_vehicle_id,
            "old_driver_id":   old_driver_id,
            "new_driver_id":   final_driver_id,
            "vehicle_changed": vehicle_changed,
            "driver_changed":  driver_changed,
            "new_token_id":    new_token_id,
        })

    _LAST_OPTIMIZATION_RESULT = {
        "triggered_at": datetime.now().isoformat(),
        "trigger":      trigger,
        "scope":        scope,
        "reassigned":   reassigned,
        "unchanged":    unchanged,
        "total_trips":  len(pending_trips),
        "score_before": round(old_score, 4),
        "score_after":  round(new_score, 4),
        "improvement":  round(
            ((new_score - old_score) / old_score * 100) if old_score > 0 else 0.0, 2
        ),
    }


# ===========================================================================
# DISRUPTION HANDLERS
# ===========================================================================

def _handle_vehicle_breakdown(trip_id: str) -> dict:
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}
    if trip.status not in [TripStatus.ONGOING, TripStatus.ALLOCATED]:
        return {"success": False, "errors": [f"Trip '{trip_id}' is not active. Status: {trip.status}."]}

    broken_vehicle = next((v for v in _get_vp() if v.vehicle_id == trip.assigned_vehicle_id), None)
    if broken_vehicle:
        broken_vehicle.current_status = VehicleStatus.MAINTENANCE
        try:
            from maintenance_service.engines.maintenance_task_manager import create_vehicle_maintenance_task
            from maintenance_service.models import TaskType
            create_vehicle_maintenance_task(
                vehicle_id=broken_vehicle.vehicle_id, vehicle_reg=broken_vehicle.registration_number,
                task_type=TaskType.REPAIR, km_at_trigger=broken_vehicle.odometer_km,
                km_since_service=broken_vehicle.odometer_km - broken_vehicle.last_service_odometer_km,
                message=f"Vehicle {broken_vehicle.registration_number} locked due to breakdown on trip {trip_id}.",
            )
        except Exception:
            pass

    trip.assigned_vehicle_id = None
    replacement = select_best_vehicle(trip, _get_vp())

    if not replacement:
        trip.status = TripStatus.APPROVED
        pickup_lat = trip.current_latitude or -29.3167
        pickup_lon = trip.current_longitude or 27.4833
        standby_result = escalate_to_standby(trip_id, pickup_lat, pickup_lon)
        return {**standby_result, "disruption": DisruptionType.VEHICLE_BREAKDOWN}

    replacement.current_status = VehicleStatus.ON_TRIP
    trip.assigned_vehicle_id = replacement.vehicle_id

    return {
        "success": True, "trip_id": trip_id,
        "disruption": DisruptionType.VEHICLE_BREAKDOWN,
        "replacement_vehicle": {
            "vehicle_id": replacement.vehicle_id,
            "registration": replacement.registration_number,
            "type": replacement.vehicle_type,
        },
        "message": f"Replacement vehicle {replacement.registration_number} assigned.",
    }


def _handle_driver_emergency(trip_id: str) -> dict:
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}
    if trip.status not in [TripStatus.ONGOING, TripStatus.ALLOCATED]:
        return {"success": False, "errors": [f"Trip '{trip_id}' is not active. Status: {trip.status}."]}

    affected_driver = next((d for d in _get_dp() if d.driver_id == trip.assigned_driver_id), None)
    if affected_driver:
        affected_driver.status = DriverStatus.OFF_DUTY
        affected_driver.current_vehicle_id = None

    trip.assigned_driver_id = None
    replacement = select_best_driver(_get_dp())

    if not replacement:
        return {"success": False, "trip_id": trip_id,
                "errors": ["No available driver found. Fleet Manager intervention required."]}

    replacement.status = DriverStatus.ON_TRIP
    replacement.current_vehicle_id = trip.assigned_vehicle_id
    trip.assigned_driver_id = replacement.driver_id

    trip.status = TripStatus.ALLOCATED
    token_result = issue_token(trip_id)
    trip.status = TripStatus.ONGOING

    return {
        "success": True, "trip_id": trip_id,
        "disruption": DisruptionType.DRIVER_EMERGENCY,
        "replacement_driver": {"driver_id": replacement.driver_id, "name": replacement.name},
        "new_token_id": token_result.get("token_id"),
        "message": f"Replacement driver {replacement.name} assigned.",
    }


def _handle_trip_cancellation(trip_id: str) -> dict:
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}
    if trip.status not in [TripStatus.ALLOCATED, TripStatus.APPROVED]:
        return {"success": False, "errors": [
            f"Trip '{trip_id}' cannot be cancelled. Status: {trip.status}. "
            "Only ALLOCATED or APPROVED trips can be cancelled."
        ]}

    release_current_allocation(trip, _get_vp(), _get_dp())
    trip.status = TripStatus.CANCELLED
    return {"success": True, "trip_id": trip_id, "disruption": DisruptionType.TRIP_CANCELLATION,
            "message": "Trip cancelled. Vehicle and driver released."}


def _handle_employee_no_show(trip_id: str) -> dict:
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}
    if trip.status != TripStatus.ALLOCATED:
        return {"success": False, "errors": [
            f"Trip '{trip_id}' cannot be marked as no-show. Status: {trip.status}."
        ]}

    release_current_allocation(trip, _get_vp(), _get_dp())
    trip.status = TripStatus.CANCELLED
    return {"success": True, "trip_id": trip_id, "disruption": DisruptionType.EMPLOYEE_NO_SHOW,
            "message": "Employee no-show recorded. Trip cancelled. Resources released."}


def _handle_route_blocked(trip_id: str) -> dict:
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}
    if trip.status not in [TripStatus.ONGOING, TripStatus.ALLOCATED]:
        return {"success": False, "errors": [f"Trip '{trip_id}' is not active. Status: {trip.status}."]}

    release_current_allocation(trip, _get_vp(), _get_dp())

    if trip.vehicle_hint in [None, "sedan_ok"]:
        trip.vehicle_hint = "suv_preferred"
    elif trip.vehicle_hint == "suv_preferred":
        trip.vehicle_hint = "4x4_required"

    trip.status = TripStatus.APPROVED
    vehicle = select_best_vehicle(trip, _get_vp())
    driver  = select_best_driver(_get_dp())

    if not vehicle:
        pickup_lat = trip.current_latitude or -29.3167
        pickup_lon = trip.current_longitude or 27.4833
        standby_result = escalate_to_standby(trip.request_id, pickup_lat, pickup_lon)
        return {**standby_result, "disruption": DisruptionType.ROUTE_BLOCKED}

    if not driver:
        return {"success": False, "trip_id": trip_id, "disruption": DisruptionType.ROUTE_BLOCKED,
                "errors": ["No available driver for reallocation after route blockage."]}

    commit_allocation(trip, vehicle, driver, allocated_by="system-reallocation")
    token_result = issue_token(trip_id)

    return {
        "success": True, "trip_id": trip_id, "disruption": DisruptionType.ROUTE_BLOCKED,
        "updated_vehicle_hint": trip.vehicle_hint,
        "replacement_vehicle": {"vehicle_id": vehicle.vehicle_id,
                                "registration": vehicle.registration_number, "type": vehicle.vehicle_type},
        "replacement_driver": {"driver_id": driver.driver_id, "name": driver.name},
        "new_token_id": token_result.get("token_id"),
        "message": f"Route blocked. Trip reallocated with updated terrain hint '{trip.vehicle_hint}'.",
    }


def _handle_vehicle_recalled(trip_id: str) -> dict:
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}
    if trip.status not in [TripStatus.ALLOCATED, TripStatus.ONGOING]:
        return {"success": False, "errors": [
            f"Trip '{trip_id}' vehicle cannot be recalled. Status: {trip.status}."
        ]}

    recalled_vehicle = next((v for v in _get_vp() if v.vehicle_id == trip.assigned_vehicle_id), None)

    replacement = next(
        (v for v in sorted(_get_vp(), key=lambda v: v.readiness_score, reverse=True)
         if v.current_status == VehicleStatus.AVAILABLE
         and v.vehicle_id != trip.assigned_vehicle_id
         and v.capacity >= trip.passengers),
        None
    )

    if not replacement:
        if recalled_vehicle:
            recalled_vehicle.current_status = VehicleStatus.AVAILABLE
        trip.assigned_vehicle_id = None
        pickup_lat = trip.current_latitude or -29.3167
        pickup_lon = trip.current_longitude or 27.4833
        trip.status = TripStatus.APPROVED
        standby_result = escalate_to_standby(trip_id, pickup_lat, pickup_lon)
        return {**standby_result, "disruption": DisruptionType.VEHICLE_RECALLED}

    if recalled_vehicle:
        recalled_vehicle.current_status = VehicleStatus.MAINTENANCE
        try:
            from maintenance_service.engines.maintenance_task_manager import create_vehicle_maintenance_task
            from maintenance_service.models import TaskType
            create_vehicle_maintenance_task(
                vehicle_id=recalled_vehicle.vehicle_id, vehicle_reg=recalled_vehicle.registration_number,
                task_type=TaskType.INSPECTION, km_at_trigger=recalled_vehicle.odometer_km,
                km_since_service=recalled_vehicle.odometer_km - recalled_vehicle.last_service_odometer_km,
                message=f"Vehicle {recalled_vehicle.registration_number} recalled from trip {trip_id}.",
            )
        except Exception:
            pass

    replacement.current_status = VehicleStatus.ON_TRIP
    trip.assigned_vehicle_id = replacement.vehicle_id

    new_token_id = None
    if trip.status == TripStatus.ALLOCATED:
        token_result = issue_token(trip_id)
        new_token_id = token_result.get("token_id")

    return {
        "success": True, "trip_id": trip_id, "disruption": DisruptionType.VEHICLE_RECALLED,
        "replacement_vehicle": {"vehicle_id": replacement.vehicle_id,
                                "registration": replacement.registration_number, "type": replacement.vehicle_type},
        "new_token_id": new_token_id,
        "message": f"Vehicle recalled. Replacement {replacement.registration_number} assigned.",
    }


# ===========================================================================
# DISRUPTION SCOPE MAP
# ===========================================================================

_DISRUPTION_SCOPE: dict = {
    DisruptionType.VEHICLE_BREAKDOWN: "vehicles_only",
    DisruptionType.DRIVER_EMERGENCY:  "drivers_only",
    DisruptionType.TRIP_CANCELLATION: "both",
    DisruptionType.EMPLOYEE_NO_SHOW:  "both",
    DisruptionType.ROUTE_BLOCKED:     "both",
    DisruptionType.VEHICLE_RECALLED:  "vehicles_only",
}


# ===========================================================================
# MAIN EVENT HANDLER
# ===========================================================================

_RECENT_DISRUPTIONS: dict = {}


def handle_disruption(trip_id: str, disruption_type: DisruptionType) -> dict:
    now = datetime.now().timestamp()
    key = f"{trip_id}:{disruption_type}"
    last = _RECENT_DISRUPTIONS.get(key, 0)
    if now - last < 30:
        return {"success": False, "errors": [
            f"Disruption for trip '{trip_id}' was already processed. Please wait before retrying."
        ]}
    _RECENT_DISRUPTIONS[key] = now

    handlers = {
        DisruptionType.VEHICLE_BREAKDOWN: _handle_vehicle_breakdown,
        DisruptionType.DRIVER_EMERGENCY:  _handle_driver_emergency,
        DisruptionType.TRIP_CANCELLATION: _handle_trip_cancellation,
        DisruptionType.EMPLOYEE_NO_SHOW:  _handle_employee_no_show,
        DisruptionType.ROUTE_BLOCKED:     _handle_route_blocked,
        DisruptionType.VEHICLE_RECALLED:  _handle_vehicle_recalled,
    }

    handler = handlers.get(disruption_type)
    if not handler:
        return {"success": False, "errors": [f"Unknown disruption type: '{disruption_type}'."]}

    disruption_result = handler(trip_id)

    locked_trips  = _lock_in_progress_trips()
    pending_trips = [t for t in _get_pending_trips() if t.request_id != trip_id]

    warm_start = WarmStartInput(
        locked_trips=locked_trips,
        pending_trips=pending_trips,
        available_vehicles=_get_available_vehicles(),
        available_drivers=_get_available_drivers(),
        current_solution=_build_current_solution(pending_trips),
        disruption_type=disruption_type,
        triggered_at=datetime.now(),
    )

    old_score  = _compute_solution_score(pending_trips)
    opt_result = _invoke_optimization_engine(warm_start)
    new_score  = opt_result.get("score", 0.0)
    scope      = _DISRUPTION_SCOPE.get(disruption_type, "both")

    if _is_significantly_better(old_score, new_score):
        optimization_applied = True
        _apply_optimized_solution(
            opt_result["solution"], pending_trips,
            scope=scope,
            trigger="disruption:" + disruption_type.value,
            old_score=old_score,
            new_score=new_score,
        )
    else:
        optimization_applied = False

    trip = next((t for t in TRIP_REQUESTS if t.request_id == trip_id), None)
    if trip:
        notify(
            recipient_id = trip.user_id,
            message_type = "disruption_reported",
            message      = (
                f"A disruption ({disruption_type.value.replace('_', ' ')}) was reported "
                f"on your trip to {trip.destination}. "
                f"{disruption_result.get('message', 'The system is handling it.')}"
            ),
            trip_id = trip_id,
        )

    return {
        **disruption_result,
        "optimization": {
            "applied":                optimization_applied,
            "scope":                  scope,
            "old_score":              round(old_score, 4),
            "new_score":              round(new_score, 4),
            "pending_trips_affected": len(pending_trips),
            "message": (
                "Optimization applied — schedule updated."
                if optimization_applied else
                "Optimization not applied — improvement below threshold. "
                "Current assignment maintained."
            ),
        }
    }