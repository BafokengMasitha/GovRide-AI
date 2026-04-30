"""
fleet_management/engines/optimization_engine.py
"""

import json
from datetime import datetime
from typing import Optional

from fleet_management.models import (
    TripRequest, TripStatus, Vehicle, VehicleStatus,
    Driver, DriverStatus, VEHICLE_HINT_MAP, VehicleType,
)
from fleet_management.engines.vehicle_suitability_module import SUITABILITY_TABLE
from fleet_management.engines.allocation_utils import (
    select_best_vehicle, select_best_driver, commit_allocation, release_current_allocation,
)
from fleet_management.engines.token_generator_engine import issue_token

try:
    import pulp
    PULP_AVAILABLE = True
except ImportError:
    pulp = None  # type: ignore[assignment]
    PULP_AVAILABLE = False

WEIGHT_PRIORITY    = 0.40
WEIGHT_SUITABILITY = 0.35
WEIGHT_READINESS   = 0.25
CHANGE_PENALTY     = 0.10
SOLVER_TIME_LIMIT  = 30


def _get_suitability_score(trip: TripRequest, vehicle: Vehicle) -> float:
    hint = trip.vehicle_hint or "sedan_ok"
    band_scores = SUITABILITY_TABLE.get(hint, {})
    return band_scores.get(vehicle.vehicle_type.value, 0.0)


def _vehicle_satisfies_hint(trip: TripRequest, vehicle: Vehicle) -> bool:
    return _get_suitability_score(trip, vehicle) >= 0.4


def _solve_milp(trips, vehicles, drivers, current_solution):
    if not PULP_AVAILABLE or pulp is None:
        raise RuntimeError("PuLP not available")

    prob = pulp.LpProblem("GovRide_Fleet_Assignment", pulp.LpMaximize)

    feasible_pairs = [
        (t, v) for t in trips for v in vehicles
        if v.current_status == VehicleStatus.AVAILABLE
        and v.capacity >= t.passengers
        and _vehicle_satisfies_hint(t, v)
    ]
    feasible_driver_pairs = [
        (t, d) for t in trips for d in drivers
        if d.status == DriverStatus.AVAILABLE
    ]

    if not feasible_pairs or not feasible_driver_pairs:
        return {"solution": {}, "score": 0.0, "status": "Infeasible"}

    x = pulp.LpVariable.dicts(
        "assign_vehicle",
        [(t.request_id, v.vehicle_id) for t, v in feasible_pairs],
        cat="Binary",
    )
    y = pulp.LpVariable.dicts(
        "assign_driver",
        [(t.request_id, d.driver_id) for t, d in feasible_driver_pairs],
        cat="Binary",
    )

    objective_terms = []
    for t, v in feasible_pairs:
        priority    = t.priority_score or 0.5
        suitability = _get_suitability_score(t, v)
        readiness   = v.readiness_score
        base_score  = (
            priority    * WEIGHT_PRIORITY +
            suitability * WEIGHT_SUITABILITY +
            readiness   * WEIGHT_READINESS
        )
        current = current_solution.get(t.request_id, {})
        if current.get("vehicle_id") != v.vehicle_id:
            base_score -= CHANGE_PENALTY
        objective_terms.append(base_score * x[t.request_id, v.vehicle_id])

    prob += pulp.lpSum(objective_terms), "Total_Quality"

    for t in trips:
        trip_vehicle_vars = [x[t.request_id, v.vehicle_id] for t2, v in feasible_pairs if t2.request_id == t.request_id]
        if trip_vehicle_vars:
            prob += pulp.lpSum(trip_vehicle_vars) <= 1, f"OneVehicle_{t.request_id}"

    for t in trips:
        trip_driver_vars = [y[t.request_id, d.driver_id] for t2, d in feasible_driver_pairs if t2.request_id == t.request_id]
        if trip_driver_vars:
            prob += pulp.lpSum(trip_driver_vars) <= 1, f"OneDriver_{t.request_id}"

    for v in vehicles:
        vehicle_vars = [x[t.request_id, v.vehicle_id] for t, v2 in feasible_pairs if v2.vehicle_id == v.vehicle_id]
        if vehicle_vars:
            prob += pulp.lpSum(vehicle_vars) <= 1, f"OneTrip_V_{v.vehicle_id}"

    for d in drivers:
        driver_vars = [y[t.request_id, d.driver_id] for t, d2 in feasible_driver_pairs if d2.driver_id == d.driver_id]
        if driver_vars:
            prob += pulp.lpSum(driver_vars) <= 1, f"OneTrip_D_{d.driver_id}"

    for t in trips:
        vehicle_vars = [x[t.request_id, v.vehicle_id] for t2, v in feasible_pairs if t2.request_id == t.request_id]
        driver_vars  = [y[t.request_id, d.driver_id] for t2, d in feasible_driver_pairs if t2.request_id == t.request_id]
        if vehicle_vars and driver_vars:
            prob += pulp.lpSum(vehicle_vars) == pulp.lpSum(driver_vars), f"VehicleDriverParity_{t.request_id}"

    solver = pulp.PULP_CBC_CMD(timeLimit=SOLVER_TIME_LIMIT, msg=False)
    prob.solve(solver)

    status = pulp.LpStatus[prob.status]
    if status not in ["Optimal", "Not Solved"]:
        return {"solution": {}, "score": 0.0, "status": status}

    solution = {}
    for t in trips:
        assigned_vehicle = next(
            (v.vehicle_id for t2, v in feasible_pairs
             if t2.request_id == t.request_id and pulp.value(x[t.request_id, v.vehicle_id]) == 1),
            None
        )
        assigned_driver = next(
            (d.driver_id for t2, d in feasible_driver_pairs
             if t2.request_id == t.request_id and pulp.value(y[t.request_id, d.driver_id]) == 1),
            None
        )
        if assigned_vehicle and assigned_driver:
            solution[t.request_id] = {"vehicle_id": assigned_vehicle, "driver_id": assigned_driver}

    score = pulp.value(prob.objective) or 0.0
    return {"solution": solution, "score": score, "status": status}


def _build_justification(solution, trips, vehicles, drivers, current_solution, trigger, score):
    assignments = []
    changes     = []

    for trip_id, assignment in solution.items():
        trip    = next((t for t in trips if t.request_id == trip_id), None)
        vehicle = next((v for v in vehicles if v.vehicle_id == assignment["vehicle_id"]), None)
        driver  = next((d for d in drivers if d.driver_id == assignment["driver_id"]), None)
        if trip is None or vehicle is None or driver is None:
            continue

        suitability = _get_suitability_score(trip, vehicle)
        priority    = trip.priority_score or 0.5
        readiness   = vehicle.readiness_score
        comp_score  = priority*WEIGHT_PRIORITY + suitability*WEIGHT_SUITABILITY + readiness*WEIGHT_READINESS
        current     = current_solution.get(trip_id, {})
        was_changed = (
            current.get("vehicle_id") != assignment["vehicle_id"]
            or current.get("driver_id") != assignment["driver_id"]
        )

        assignments.append({
            "trip_id":      trip_id,
            "destination":  trip.destination,
            "vehicle_id":   assignment["vehicle_id"],
            "vehicle_type": vehicle.vehicle_type.value,
            "driver_id":    assignment["driver_id"],
            "driver_name":  driver.name,
            "scores": {
                "priority_score":    round(priority, 4),
                "suitability_score": round(suitability, 4),
                "readiness_score":   round(readiness, 4),
                "composite_score":   round(comp_score, 4),
            },
            "terrain_hint":   trip.vehicle_hint or "sedan_ok",
            "was_reassigned": was_changed,
            "justification":  (
                f"Trip '{trip_id}' to '{trip.destination}' assigned to "
                f"{vehicle.vehicle_type.value} ({vehicle.registration_number}) "
                f"driven by {driver.name}. "
                f"Composite score: {round(comp_score, 4)} "
                f"(priority={round(priority,4)}, suitability={round(suitability,4)}, readiness={round(readiness,4)}). "
                f"{'Reassigned.' if was_changed else 'No change.'}"
            ),
        })
        if was_changed:
            changes.append(trip_id)

    return {
        "trigger":          trigger,
        "solved_at":        datetime.now().isoformat(),
        "objective_score":  round(score, 4),
        "total_trips":      len(trips),
        "trips_assigned":   len(solution),
        "trips_unassigned": len(trips) - len(solution),
        "changes_made":     len(changes),
        "changed_trips":    changes,
        "assignments":      assignments,
        "weights_used": {
            "priority":       WEIGHT_PRIORITY,
            "suitability":    WEIGHT_SUITABILITY,
            "readiness":      WEIGHT_READINESS,
            "change_penalty": CHANGE_PENALTY,
        },
    }


def _heuristic_fallback(trips, vehicles, drivers):
    solution      = {}
    used_vehicles: set[str] = set()
    used_drivers:  set[str] = set()

    sorted_trips = sorted(trips, key=lambda t: t.priority_score or 0.0, reverse=True)

    for trip in sorted_trips:
        vehicle = next(
            (v for v in sorted(vehicles, key=lambda v: v.readiness_score, reverse=True)
             if v.vehicle_id not in used_vehicles
             and v.current_status == VehicleStatus.AVAILABLE
             and v.capacity >= trip.passengers
             and _vehicle_satisfies_hint(trip, v)),
            None
        )
        driver = next(
            (d for d in sorted(drivers, key=lambda d: d.hours_driven_this_period)
             if d.driver_id not in used_drivers
             and d.status == DriverStatus.AVAILABLE),
            None
        )
        if vehicle and driver:
            solution[trip.request_id] = {
                "vehicle_id": vehicle.vehicle_id,
                "driver_id":  driver.driver_id,
            }
            used_vehicles.add(vehicle.vehicle_id)
            used_drivers.add(driver.driver_id)

    return solution


def solve(warm_start, trigger: str = "dynamic_event") -> dict:
    trips    = warm_start.pending_trips
    vehicles = warm_start.available_vehicles
    drivers  = warm_start.available_drivers
    current  = warm_start.current_solution

    if not trips:
        return {
            "success": True, "solution": {}, "score": 0.0,
            "status": "NoTrips", "justification": {}, "changes_made": 0,
            "message": "No pending trips to optimize.",
        }

    if PULP_AVAILABLE:
        try:
            result   = _solve_milp(trips, vehicles, drivers, current)
            solution = result["solution"]
            score    = result["score"]
            status   = result["status"]
        except Exception as e:
            solution = _heuristic_fallback(trips, vehicles, drivers)
            score    = 0.0
            status   = f"HeuristicFallback (MILP error: {str(e)[:50]})"
    else:
        solution = _heuristic_fallback(trips, vehicles, drivers)
        score    = sum((t.priority_score or 0.5) for t in trips if t.request_id in solution)
        status   = "HeuristicFallback (PuLP not installed)"

    justification = _build_justification(solution, trips, vehicles, drivers, current, trigger, score)
    changes_made  = justification["changes_made"]

    return {
        "success":       True,
        "solution":      solution,
        "score":         score,
        "status":        status,
        "justification": justification,
        "changes_made":  changes_made,
        "message": (
            f"Optimization complete. {len(solution)}/{len(trips)} trips assigned. "
            f"{changes_made} reassignment(s) made. Status: {status}."
        ),
    }


def batch_solve(trip_date: datetime, vehicle_type_filter: Optional[str] = None) -> dict:
    from fleet_management.engines.dynamic_reallocation_engine import (
        WarmStartInput, DisruptionType,
        _get_pending_trips, _get_available_vehicles,
        _get_available_drivers, _build_current_solution,
        _apply_optimized_solution,
    )

    pending = [t for t in _get_pending_trips() if t.trip_date.date() == trip_date.date()]
    if vehicle_type_filter:
        pending = [t for t in pending if t.vehicle_hint == vehicle_type_filter]

    if not pending:
        return {
            "success": True,
            "message": f"No pending trips for {trip_date.date()}.",
            "trips_optimized": 0,
        }

    warm_start = WarmStartInput(
        locked_trips=[],
        pending_trips=pending,
        available_vehicles=_get_available_vehicles(),
        available_drivers=_get_available_drivers(),
        current_solution=_build_current_solution(pending),
        disruption_type=DisruptionType.TRIP_CANCELLATION,
        triggered_at=datetime.now(),
    )

    result = solve(warm_start, trigger="batch")

    # Apply solution globally with token regeneration and notifications
    if result.get("solution"):
        _apply_optimized_solution(
            result["solution"],
            pending,
            scope="both",
            trigger="batch_solve",
            old_score=0.0,
            new_score=result.get("score", 0.0),
        )

    result["trips_optimized"] = len(pending)
    return result