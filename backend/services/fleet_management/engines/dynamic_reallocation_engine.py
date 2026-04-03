"""
fleet_management/engines/dynamic_reallocation_engine.py
--------------------------------------------------------
Responsible for:
  1. Detecting and handling fleet disruption events
  2. Locking in-progress trip states during recalculation
  3. Rebuilding updated vehicle/driver pools and constraints
  4. Preparing warm-start MILP inputs for the Optimization Engine
  5. Invoking the Optimization Engine (stubbed — to be wired in later)
  6. Deciding whether the new solution is significantly better
  7. Pushing schedule updates or maintaining current assignment

Design reference:
  - "Event Listener + Recalculator"
  - "Detects disruptions: Breakdown, Driver unavailable, Emergency trip,
     Weather/road issues"
  - "Recalculates: Updated vehicle pool, Updated driver pool,
     Updated priority, Updated feasibility constraints"
  - "Prepares warm-start MILP inputs"
  - "Invokes Optimization Engine only when needed"

Flowchart (from design):
  Event: High-Priority Trip OR Vehicle Breakdown
    -> Lock In-Progress Trip States
    -> Trigger MIP Warm-Start for Pending Pool
    -> Is New Solution Significantly Better?
        Yes -> Push Schedule Updates to Driver/Passenger Apps
        No  -> Maintain Current Assignment to Avoid Confusion

Disruption scenarios handled:
  1. VEHICLE_BREAKDOWN      -- vehicle fails mid-trip
  2. DRIVER_EMERGENCY       -- driver incapacitated mid-trip
  3. TRIP_CANCELLATION      -- trip cancelled after allocation
  4. EMPLOYEE_NO_SHOW       -- employee did not arrive at pickup
  5. ROUTE_BLOCKED          -- road impassable (flood, landslide)
  6. VEHICLE_RECALLED       -- Fleet Manager recalls vehicle for priority trip

Improvement threshold:
  A new solution is considered "significantly better" if it improves
  the overall allocation score by more than IMPROVEMENT_THRESHOLD (15%).
  Below this threshold, the disruption to drivers and employees from
  reassignment outweighs the benefit.
  Reference: Psaraftis et al. (Dynamic Vehicle Routing, 2016)
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from fleet_management.models import (
    TripRequest,
    TripStatus,
    Vehicle,
    VehicleStatus,
    Driver,
    DriverStatus,
)
from fleet_management.engines.trip_request_processor import (
    TRIP_REQUESTS,
    get_trip,
)
from fleet_management.engines.heuristic_allocation_engine import (
    VEHICLE_POOL,
    DRIVER_POOL,
)
from fleet_management.engines.allocation_utils import (
    select_best_vehicle,
    select_best_driver,
    commit_allocation,
    release_current_allocation,
)
from fleet_management.engines.token_generator_engine import issue_token
from fleet_management.engines.standby_market_engine import escalate_to_standby


# ===========================================================================
# CONSTANTS
# ===========================================================================

IMPROVEMENT_THRESHOLD = 0.15  # 15% improvement required to push new solution


# ===========================================================================
# DISRUPTION EVENT TYPES
# ===========================================================================

class DisruptionType(str, Enum):
    VEHICLE_BREAKDOWN  = "vehicle_breakdown"
    DRIVER_EMERGENCY   = "driver_emergency"
    TRIP_CANCELLATION  = "trip_cancellation"
    EMPLOYEE_NO_SHOW   = "employee_no_show"
    ROUTE_BLOCKED      = "route_blocked"
    VEHICLE_RECALLED   = "vehicle_recalled"


# ===========================================================================
# WARM-START MILP INPUT STRUCTURE
# ===========================================================================

class WarmStartInput:
    """
    Structured input prepared for the Optimization Engine.

    Design reference:
      "Prepares warm-start MILP inputs"
      A warm-start provides the MILP solver with a feasible initial solution
      (current allocation) so it doesn't start from scratch. This significantly
      reduces solve time for real-time reallocation.
      Reference: Psaraftis et al. (Dynamic Vehicle Routing, 2016)

    Fields:
      locked_trips      -- trips currently ONGOING or ARRIVING (cannot be changed)
      pending_trips     -- trips APPROVED or ALLOCATED (can be reassigned)
      available_vehicles -- vehicles currently free for allocation
      available_drivers  -- drivers currently free for allocation
      current_solution  -- existing allocation as warm-start baseline
      disruption_type   -- what triggered this reallocation
      triggered_at      -- when the event occurred
    """
    def __init__(
        self,
        locked_trips: list[TripRequest],
        pending_trips: list[TripRequest],
        available_vehicles: list[Vehicle],
        available_drivers: list[Driver],
        current_solution: dict,
        disruption_type: DisruptionType,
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

def _lock_in_progress_trips() -> list[TripRequest]:
    """
    Returns all trips currently ONGOING or ARRIVING.
    These trips are locked — their allocations cannot be changed
    during recalculation because drivers and vehicles are already
    committed and passengers are in transit.

    Design reference:
      "Lock In-Progress Trip States" (flowchart step 1)
    """
    return [
        t for t in TRIP_REQUESTS
        if t.status in [TripStatus.ONGOING, TripStatus.ARRIVING]
    ]


def _get_pending_trips() -> list[TripRequest]:
    """
    Returns all trips that are APPROVED or ALLOCATED.
    These are the trips that can be reassigned by the optimization engine.

    Design reference:
      "Trigger MIP Warm-Start for Pending Pool" (flowchart step 2)
    """
    return [
        t for t in TRIP_REQUESTS
        if t.status in [TripStatus.APPROVED, TripStatus.ALLOCATED]
    ]


def _get_available_vehicles() -> list[Vehicle]:
    """Returns vehicles currently available for allocation."""
    return [v for v in VEHICLE_POOL if v.current_status == VehicleStatus.AVAILABLE]


def _get_available_drivers() -> list[Driver]:
    """Returns drivers currently available for allocation."""
    return [d for d in DRIVER_POOL if d.status == DriverStatus.AVAILABLE]


def _build_current_solution(pending_trips: list[TripRequest]) -> dict:
    """
    Captures the current allocation state as a warm-start baseline.
    Maps trip_id -> {vehicle_id, driver_id} for all allocated trips.

    Design reference:
      Warm-start provides the MILP solver with a feasible initial solution
      so it can improve from the current state rather than starting cold.
    """
    return {
        t.request_id: {
            "vehicle_id": t.assigned_vehicle_id,
            "driver_id": t.assigned_driver_id,
        }
        for t in pending_trips
        if t.assigned_vehicle_id and t.assigned_driver_id
    }


def _compute_solution_score(trips: list[TripRequest]) -> float:
    """
    Computes a simple heuristic score for the current allocation.
    Used to determine if the new solution is significantly better.

    Score = average readiness score of allocated vehicles across all trips.
    Higher is better.

    Design reference:
      "Is New Solution Significantly Better?" (flowchart decision)
      In production, the Optimization Engine returns its own objective value.
      This heuristic score is used until the MILP solver is wired in.
    """
    scores = []
    for trip in trips:
        if trip.assigned_vehicle_id:
            vehicle = next(
                (v for v in VEHICLE_POOL if v.vehicle_id == trip.assigned_vehicle_id),
                None
            )
            if vehicle:
                scores.append(vehicle.readiness_score)
    return sum(scores) / len(scores) if scores else 0.0


def _is_significantly_better(old_score: float, new_score: float) -> bool:
    """
    Determines if the new solution is worth the disruption of reassignment.

    Design reference:
      "Is New Solution Significantly Better?" (flowchart decision)
      Psaraftis et al. (2016): unnecessary reassignments cause confusion
      and reduce trust in the system. Only push updates if the improvement
      exceeds the threshold.

    Threshold: 15% improvement required.
    """
    if old_score == 0.0:
        return new_score > 0.0
    return (new_score - old_score) / old_score >= IMPROVEMENT_THRESHOLD


# ===========================================================================
# OPTIMIZATION ENGINE STUB
# ===========================================================================

def _invoke_optimization_engine(warm_start: WarmStartInput) -> dict:
    """
    STUB — Invokes the Optimization Engine with warm-start inputs.

    Design reference:
      "Invokes Optimization Engine only when needed"
      "Prepares warm-start MILP inputs"

    This stub uses the heuristic allocation engine as a fallback until
    the MILP solver (optimization_engine.py) is built and wired in.

    When optimization_engine.py is ready, replace this function body with:
      from fleet_management.engines.optimization_engine import solve
      return solve(warm_start)

    Returns a dict with:
      - success (bool)
      - solution: dict mapping trip_id -> {vehicle_id, driver_id}
      - score: float (objective value)
    """
    solution = {}
    score    = 0.0

    for trip in warm_start.pending_trips:
        vehicle = select_best_vehicle(trip, VEHICLE_POOL)
        driver  = select_best_driver(DRIVER_POOL)

        if vehicle and driver:
            solution[trip.request_id] = {
                "vehicle_id": vehicle.vehicle_id,
                "driver_id":  driver.driver_id,
            }
            score += vehicle.readiness_score
        else:
            solution[trip.request_id] = {
                "vehicle_id": None,
                "driver_id":  None,
            }

    avg_score = score / len(warm_start.pending_trips) if warm_start.pending_trips else 0.0

    return {
        "success": True,
        "solution": solution,
        "score": avg_score,
    }


# ===========================================================================
# DISRUPTION HANDLERS
# ===========================================================================

def _handle_vehicle_breakdown(trip_id: str) -> dict:
    """
    Vehicle has broken down mid-trip.
    Releases the broken vehicle to MAINTENANCE.
    Attempts to find a replacement vehicle.
    Driver stays assigned if a new vehicle is found.

    Design reference:
      "Breakdown" disruption type.
      Vehicle goes to MAINTENANCE — not AVAILABLE.
      Trip stays ONGOING with a new vehicle assignment.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status not in [TripStatus.ONGOING, TripStatus.ALLOCATED]:
        return {
            "success": False,
            "errors": [f"Trip '{trip_id}' is not active. Status: {trip.status}."]
        }

    # Send broken vehicle to MAINTENANCE
    broken_vehicle = next(
        (v for v in VEHICLE_POOL if v.vehicle_id == trip.assigned_vehicle_id), None
    )
    if broken_vehicle:
        broken_vehicle.current_status = VehicleStatus.MAINTENANCE

    # Clear vehicle assignment and find a replacement
    trip.assigned_vehicle_id = None

    replacement = select_best_vehicle(trip, VEHICLE_POOL)
    if not replacement:
        # No government vehicle — escalate to standby
        trip.status = TripStatus.APPROVED  # Reset for standby escalation
        pickup_lat = trip.current_latitude or -29.3167
        pickup_lon = trip.current_longitude or 27.4833
        standby_result = escalate_to_standby(trip_id, pickup_lat, pickup_lon)
        return {
            **standby_result,
            "disruption": DisruptionType.VEHICLE_BREAKDOWN,
        }

    replacement.current_status = VehicleStatus.ON_TRIP
    trip.assigned_vehicle_id = replacement.vehicle_id

    return {
        "success": True,
        "trip_id": trip_id,
        "disruption": DisruptionType.VEHICLE_BREAKDOWN,
        "replacement_vehicle": {
            "vehicle_id": replacement.vehicle_id,
            "registration": replacement.registration_number,
            "type": replacement.vehicle_type,
        },
        "message": f"Replacement vehicle {replacement.registration_number} assigned.",
    }


def _handle_driver_emergency(trip_id: str) -> dict:
    """
    Driver has become incapacitated mid-trip.
    Releases the driver and finds a replacement.
    Vehicle stays assigned if a new driver is found.

    Design reference:
      "Driver unavailable" disruption type.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status not in [TripStatus.ONGOING, TripStatus.ALLOCATED]:
        return {
            "success": False,
            "errors": [f"Trip '{trip_id}' is not active. Status: {trip.status}."]
        }

    # Release the incapacitated driver
    affected_driver = next(
        (d for d in DRIVER_POOL if d.driver_id == trip.assigned_driver_id), None
    )
    if affected_driver:
        affected_driver.status = DriverStatus.OFF_DUTY
        affected_driver.current_vehicle_id = None

    trip.assigned_driver_id = None

    # Find a replacement driver
    replacement = select_best_driver(DRIVER_POOL)
    if not replacement:
        return {
            "success": False,
            "trip_id": trip_id,
            "errors": [
                "No available driver found for replacement. "
                "Fleet Manager intervention required."
            ]
        }

    replacement.status = DriverStatus.ON_TRIP
    replacement.current_vehicle_id = trip.assigned_vehicle_id
    trip.assigned_driver_id = replacement.driver_id

    # Issue a new token for the replacement driver
    trip.status = TripStatus.ALLOCATED  # Reset for token reissue
    token_result = issue_token(trip_id)
    trip.status = TripStatus.ONGOING    # Restore to ongoing

    return {
        "success": True,
        "trip_id": trip_id,
        "disruption": DisruptionType.DRIVER_EMERGENCY,
        "replacement_driver": {
            "driver_id": replacement.driver_id,
            "name": replacement.name,
        },
        "new_token_id": token_result.get("token_id"),
        "message": f"Replacement driver {replacement.name} assigned.",
    }


def _handle_trip_cancellation(trip_id: str) -> dict:
    """
    Trip cancelled after allocation.
    Releases vehicle and driver back to AVAILABLE.
    No reallocation needed.

    Design reference:
      Cancellation after allocation — release resources and close trip.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status not in [TripStatus.ALLOCATED, TripStatus.APPROVED]:
        return {
            "success": False,
            "errors": [
                f"Trip '{trip_id}' cannot be cancelled. "
                f"Status: {trip.status}. "
                "Only ALLOCATED or APPROVED trips can be cancelled."
            ]
        }

    release_current_allocation(trip, VEHICLE_POOL, DRIVER_POOL)
    trip.status = TripStatus.CANCELLED

    return {
        "success": True,
        "trip_id": trip_id,
        "disruption": DisruptionType.TRIP_CANCELLATION,
        "message": "Trip cancelled. Vehicle and driver released.",
    }


def _handle_employee_no_show(trip_id: str) -> dict:
    """
    Employee did not arrive at the pickup location.
    Releases vehicle and driver. Trip is cancelled.

    Design reference:
      Employee no-show — resources wasted, trip closed.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status != TripStatus.ALLOCATED:
        return {
            "success": False,
            "errors": [
                f"Trip '{trip_id}' cannot be marked as no-show. "
                f"Status: {trip.status}."
            ]
        }

    release_current_allocation(trip, VEHICLE_POOL, DRIVER_POOL)
    trip.status = TripStatus.CANCELLED

    return {
        "success": True,
        "trip_id": trip_id,
        "disruption": DisruptionType.EMPLOYEE_NO_SHOW,
        "message": "Employee no-show recorded. Trip cancelled. Resources released.",
    }


def _handle_route_blocked(trip_id: str) -> dict:
    """
    Route is impassable — flood, landslide, or road closure.
    Common in Lesotho's mountain districts.

    The terrain hint may need to change (e.g. from sedan_ok to 4x4_required)
    so both vehicle and driver are released and fully reallocated.

    Design reference:
      "Weather/road issues" disruption type.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status not in [TripStatus.ONGOING, TripStatus.ALLOCATED]:
        return {
            "success": False,
            "errors": [f"Trip '{trip_id}' is not active. Status: {trip.status}."]
        }

    # Release current vehicle and driver — terrain may require different vehicle
    release_current_allocation(trip, VEHICLE_POOL, DRIVER_POOL)

    # Upgrade terrain hint — route blockage often means rougher terrain needed
    if trip.vehicle_hint in [None, "sedan_ok"]:
        trip.vehicle_hint = "suv_preferred"
    elif trip.vehicle_hint == "suv_preferred":
        trip.vehicle_hint = "4x4_required"

    # Reallocate with updated terrain hint
    trip.status = TripStatus.APPROVED
    vehicle = select_best_vehicle(trip, VEHICLE_POOL)
    driver  = select_best_driver(DRIVER_POOL)

    if not vehicle:
        pickup_lat = trip.current_latitude or -29.3167
        pickup_lon = trip.current_longitude or 27.4833
        standby_result = escalate_to_standby(trip.request_id, pickup_lat, pickup_lon)
        return {
            **standby_result,
            "disruption": DisruptionType.ROUTE_BLOCKED,
        }

    if not driver:
        return {
            "success": False,
            "trip_id": trip_id,
            "disruption": DisruptionType.ROUTE_BLOCKED,
            "errors": ["No available driver for reallocation after route blockage."]
        }

    commit_allocation(trip, vehicle, driver, allocated_by="system-reallocation")
    token_result = issue_token(trip_id)

    return {
        "success": True,
        "trip_id": trip_id,
        "disruption": DisruptionType.ROUTE_BLOCKED,
        "updated_vehicle_hint": trip.vehicle_hint,
        "replacement_vehicle": {
            "vehicle_id": vehicle.vehicle_id,
            "registration": vehicle.registration_number,
            "type": vehicle.vehicle_type,
        },
        "replacement_driver": {
            "driver_id": driver.driver_id,
            "name": driver.name,
        },
        "new_token_id": token_result.get("token_id"),
        "message": (
            f"Route blocked. Trip reallocated with updated terrain hint "
            f"'{trip.vehicle_hint}'."
        ),
    }


def _handle_vehicle_recalled(trip_id: str) -> dict:
    """
    Fleet Manager recalls the vehicle for a higher-priority trip.
    Releases the recalled vehicle and finds a replacement.
    Driver stays assigned if a new vehicle is found.

    Design reference:
      "Vehicle recalled by Fleet Manager" disruption type.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status not in [TripStatus.ALLOCATED, TripStatus.ONGOING]:
        return {
            "success": False,
            "errors": [
                f"Trip '{trip_id}' vehicle cannot be recalled. "
                f"Status: {trip.status}."
            ]
        }

    # Important: find replacement BEFORE releasing the recalled vehicle.
    # If we release first, the recalled vehicle becomes AVAILABLE and
    # gets selected as its own replacement — same bug as fleet_manager_override.
    recalled_vehicle = next(
        (v for v in VEHICLE_POOL if v.vehicle_id == trip.assigned_vehicle_id), None
    )

    # Temporarily clear vehicle hint reference for selection
    # so the recalled vehicle is excluded (it's still ON_TRIP at this point)
    replacement = next(
        (
            v for v in sorted(VEHICLE_POOL, key=lambda v: v.readiness_score, reverse=True)
            if v.current_status == VehicleStatus.AVAILABLE
            and v.vehicle_id != trip.assigned_vehicle_id
            and v.capacity >= trip.passengers
        ),
        None
    )

    if not replacement:
        # Release the recalled vehicle before escalating
        if recalled_vehicle:
            recalled_vehicle.current_status = VehicleStatus.AVAILABLE
        trip.assigned_vehicle_id = None
        pickup_lat = trip.current_latitude or -29.3167
        pickup_lon = trip.current_longitude or 27.4833
        trip.status = TripStatus.APPROVED
        standby_result = escalate_to_standby(trip_id, pickup_lat, pickup_lon)
        return {
            **standby_result,
            "disruption": DisruptionType.VEHICLE_RECALLED,
        }

    # Now safe to release the recalled vehicle
    if recalled_vehicle:
        recalled_vehicle.current_status = VehicleStatus.AVAILABLE

    replacement.current_status = VehicleStatus.ON_TRIP
    trip.assigned_vehicle_id = replacement.vehicle_id

    # Reissue token if trip was allocated but not yet started
    new_token_id = None
    if trip.status == TripStatus.ALLOCATED:
        token_result = issue_token(trip_id)
        new_token_id = token_result.get("token_id")

    return {
        "success": True,
        "trip_id": trip_id,
        "disruption": DisruptionType.VEHICLE_RECALLED,
        "replacement_vehicle": {
            "vehicle_id": replacement.vehicle_id,
            "registration": replacement.registration_number,
            "type": replacement.vehicle_type,
        },
        "new_token_id": new_token_id,
        "message": f"Vehicle recalled. Replacement {replacement.registration_number} assigned.",
    }


# ===========================================================================
# MAIN EVENT HANDLER
# ===========================================================================

def handle_disruption(trip_id: str, disruption_type: DisruptionType) -> dict:
    """
    Main entry point for all disruption events.
    Routes to the correct handler based on disruption type.

    Flowchart:
      Event detected
        -> Lock in-progress trips
        -> Recalculate pending pool
        -> Prepare warm-start inputs
        -> Invoke Optimization Engine (stubbed)
        -> Is new solution significantly better?
            Yes -> Push updates
            No  -> Maintain current assignment

    Design reference:
      "Invokes Optimization Engine only when needed"
      The optimization step runs AFTER the disruption is handled to
      check if the broader pending pool can be improved. The disruption
      handler resolves the immediate problem; the optimizer checks
      if any knock-on reallocation is worth making.
    """

    # Step 1 — Route to the correct disruption handler
    handlers = {
        DisruptionType.VEHICLE_BREAKDOWN:  _handle_vehicle_breakdown,
        DisruptionType.DRIVER_EMERGENCY:   _handle_driver_emergency,
        DisruptionType.TRIP_CANCELLATION:  _handle_trip_cancellation,
        DisruptionType.EMPLOYEE_NO_SHOW:   _handle_employee_no_show,
        DisruptionType.ROUTE_BLOCKED:      _handle_route_blocked,
        DisruptionType.VEHICLE_RECALLED:   _handle_vehicle_recalled,
    }

    handler = handlers.get(disruption_type)
    if not handler:
        return {
            "success": False,
            "errors": [f"Unknown disruption type: '{disruption_type}'."]
        }

    disruption_result = handler(trip_id)

    # Step 2 — Lock in-progress trips
    locked_trips  = _lock_in_progress_trips()
    pending_trips = _get_pending_trips()

    # Step 3 — Build warm-start inputs for optimization engine
    warm_start = WarmStartInput(
        locked_trips=locked_trips,
        pending_trips=pending_trips,
        available_vehicles=_get_available_vehicles(),
        available_drivers=_get_available_drivers(),
        current_solution=_build_current_solution(pending_trips),
        disruption_type=disruption_type,
        triggered_at=datetime.now(),
    )

    # Capture current solution score before optimization
    old_score = _compute_solution_score(pending_trips)

    # Step 4 — Invoke optimization engine (stubbed)
    opt_result = _invoke_optimization_engine(warm_start)

    # Step 5 — Is the new solution significantly better?
    new_score = opt_result.get("score", 0.0)

    if _is_significantly_better(old_score, new_score):
        # Push the optimized solution
        optimization_applied = True
        _apply_optimized_solution(opt_result["solution"], pending_trips)
    else:
        # Maintain current assignment — disruption not worth cascade of changes
        optimization_applied = False

    return {
        **disruption_result,
        "optimization": {
            "applied": optimization_applied,
            "old_score": round(old_score, 4),
            "new_score": round(new_score, 4),
            "pending_trips_affected": len(pending_trips),
            "message": (
                "Optimization applied — schedule updated."
                if optimization_applied else
                "Optimization not applied — improvement below threshold. "
                "Current assignment maintained."
            ),
        }
    }


def _apply_optimized_solution(solution: dict, pending_trips: list[TripRequest]) -> None:
    """
    Applies the optimized solution to the pending trip pool.
    Updates vehicle and driver assignments for all affected trips.

    Design reference:
      "Push Schedule Updates to Driver/Passenger Apps" (flowchart)
      In production, this also triggers notifications via the
      Notification Service. Stubbed here — notification calls will
      be added when the Notification Service is built.
    """
    for trip in pending_trips:
        assignment = solution.get(trip.request_id)
        if not assignment:
            continue

        new_vehicle_id = assignment.get("vehicle_id")
        new_driver_id  = assignment.get("driver_id")

        if not new_vehicle_id or not new_driver_id:
            continue

        # Only update if assignment has changed
        if (trip.assigned_vehicle_id == new_vehicle_id and
                trip.assigned_driver_id == new_driver_id):
            continue

        # Release current allocation and apply new one
        release_current_allocation(trip, VEHICLE_POOL, DRIVER_POOL)

        new_vehicle = next(
            (v for v in VEHICLE_POOL if v.vehicle_id == new_vehicle_id), None
        )
        new_driver = next(
            (d for d in DRIVER_POOL if d.driver_id == new_driver_id), None
        )

        if new_vehicle and new_driver:
            commit_allocation(
                trip, new_vehicle, new_driver,
                allocated_by="system-optimization"
            )