"""
fleet_management/engines/optimization_engine.py
-------------------------------------------------
Mixed Integer Linear Programming (MILP) Core for fleet assignment optimization.

Design reference:
  "Optimization Engine (Mixed Integer Linear Programming Core —
   Event-Driven + Batch Solver)"
  "Not used continuously — only triggered when needed."

Triggers:
  A) Batch Solve — many trips requiring the same vehicle type arrive for same day
  B) Dynamic Events — Dynamic Reallocation Engine requests a solve

Inputs:
  - Trip data & priority scores (P_i from Priority Policy Engine)
  - Vehicle & driver availability (from Driver/Vehicle State Manager)
  - Terrain & operational constraints (vehicle hints from Vehicle Suitability Module)

Outputs:
  - Updated assignment matrix (trip → vehicle/driver mapping)
  - Minimal-change reassignments (stability constraint — don't disrupt unnecessarily)
  - Auditable justification JSON (explainability — why each assignment was made)

MILP Formulation:
  Decision variables:
    x[i,j] ∈ {0,1} — 1 if trip i is assigned to vehicle j, 0 otherwise
    y[i,k] ∈ {0,1} — 1 if trip i is assigned to driver k, 0 otherwise

  Objective (maximise):
    Σ x[i,j] × (priority[i] × 0.40 +
                 suitability[i,j] × 0.35 +
                 readiness[j] × 0.25)
    - change_penalty × Σ change[i] × 0.10

  Constraints:
    1. Each trip assigned to at most one vehicle
    2. Each trip assigned to at most one driver
    3. Each vehicle assigned to at most one trip
    4. Each driver assigned to at most one trip
    5. Vehicle must satisfy terrain hint (vehicle type constraint)
    6. Vehicle capacity must cover trip passengers
    7. Driver must be AVAILABLE (not suspended or on_trip)
    8. Warm-start: penalise changes from current solution (stability)

  change_penalty — discourages unnecessary reassignments that confuse
  drivers and passengers. Reference: Psaraftis et al. (2016).

Library: PuLP (MIT license, includes CBC solver by default)
  Install: pip install pulp
  Falls back to heuristic allocation if PuLP is not installed.
"""

import json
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
from fleet_management.engines.vehicle_suitability_module import SUITABILITY_TABLE
from fleet_management.engines.allocation_utils import (
    select_best_vehicle,
    select_best_driver,
    commit_allocation,
    release_current_allocation,
)
from fleet_management.engines.token_generator_engine import issue_token

try:
    import pulp
    PULP_AVAILABLE = True
except ImportError:
    pulp = None  # type: ignore[assignment]
    PULP_AVAILABLE = False


# ===========================================================================
# CONSTANTS
# ===========================================================================

# Objective function weights
WEIGHT_PRIORITY    = 0.40   # Trip priority score P_i
WEIGHT_SUITABILITY = 0.35   # Terrain-vehicle suitability
WEIGHT_READINESS   = 0.25   # Vehicle readiness score

# Stability penalty — penalises changing an existing allocation
# Reference: Psaraftis et al. (Dynamic Vehicle Routing, 2016)
CHANGE_PENALTY     = 0.10

# Solver time limit in seconds — prevents blocking on hard instances
SOLVER_TIME_LIMIT  = 30


# ===========================================================================
# SUITABILITY LOOKUP
# ===========================================================================

def _get_suitability_score(trip: TripRequest, vehicle: Vehicle) -> float:
    """
    Returns the suitability score for a vehicle given the trip's terrain hint.

    Design reference:
      "Terrain & Operational Constraints" input to the MILP.
      Uses SUITABILITY_TABLE from vehicle_suitability_module.
    """
    hint = trip.vehicle_hint or "sedan_ok"
    band_scores = SUITABILITY_TABLE.get(hint, {})
    return band_scores.get(vehicle.vehicle_type.value, 0.0)


def _vehicle_satisfies_hint(trip: TripRequest, vehicle: Vehicle) -> bool:
    """
    Hard constraint — vehicle type must satisfy terrain hint.
    Returns False if the vehicle cannot safely handle the terrain.
    A suitability score below 0.4 is considered unsafe.
    """
    return _get_suitability_score(trip, vehicle) >= 0.4


# ===========================================================================
# MILP SOLVER
# ===========================================================================

def _solve_milp(
    trips: list[TripRequest],
    vehicles: list[Vehicle],
    drivers: list[Driver],
    current_solution: dict,
) -> dict:
    """
    Solves the trip-vehicle-driver assignment problem using PuLP MILP.

    Formulation:
      Maximise total allocation quality subject to:
        - Each trip gets at most one vehicle and one driver
        - Each vehicle and driver used at most once
        - Vehicle must satisfy terrain hint and capacity
        - Stability penalty for changing existing assignments

    Returns:
      - solution: dict mapping trip_id -> {vehicle_id, driver_id}
      - score: float (objective value)
      - status: str (Optimal / Feasible / Infeasible)
    """
    if not PULP_AVAILABLE or pulp is None:
        raise RuntimeError("PuLP not available")

    prob = pulp.LpProblem("GovRide_Fleet_Assignment", pulp.LpMaximize)

    # Filter to feasible trip-vehicle pairs (hard constraints first)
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

    # Decision variables
    # x[trip_id, vehicle_id] = 1 if trip assigned to vehicle
    x = pulp.LpVariable.dicts(
        "assign_vehicle",
        [(t.request_id, v.vehicle_id) for t, v in feasible_pairs],
        cat="Binary",
    )

    # y[trip_id, driver_id] = 1 if trip assigned to driver
    y = pulp.LpVariable.dicts(
        "assign_driver",
        [(t.request_id, d.driver_id) for t, d in feasible_driver_pairs],
        cat="Binary",
    )

    # Objective function
    # Maximise: Σ x[i,j] * (priority*0.4 + suitability*0.35 + readiness*0.25)
    #         - change_penalty * Σ change indicator
    objective_terms = []

    for t, v in feasible_pairs:
        priority    = t.priority_score or 0.5   # Default if not scored yet
        suitability = _get_suitability_score(t, v)
        readiness   = v.readiness_score

        base_score = (
            priority    * WEIGHT_PRIORITY +
            suitability * WEIGHT_SUITABILITY +
            readiness   * WEIGHT_READINESS
        )

        # Apply stability penalty if this changes the current assignment
        current = current_solution.get(t.request_id, {})
        is_change = current.get("vehicle_id") != v.vehicle_id
        if is_change:
            base_score -= CHANGE_PENALTY

        objective_terms.append(base_score * x[t.request_id, v.vehicle_id])

    prob += pulp.lpSum(objective_terms), "Total_Quality"

    # Constraint 1 — each trip assigned to at most one vehicle
    for t in trips:
        trip_vehicle_vars = [
            x[t.request_id, v.vehicle_id]
            for t2, v in feasible_pairs
            if t2.request_id == t.request_id
        ]
        if trip_vehicle_vars:
            prob += pulp.lpSum(trip_vehicle_vars) <= 1, f"OneVehicle_{t.request_id}"

    # Constraint 2 — each trip assigned to at most one driver
    for t in trips:
        trip_driver_vars = [
            y[t.request_id, d.driver_id]
            for t2, d in feasible_driver_pairs
            if t2.request_id == t.request_id
        ]
        if trip_driver_vars:
            prob += pulp.lpSum(trip_driver_vars) <= 1, f"OneDriver_{t.request_id}"

    # Constraint 3 — each vehicle used at most once
    for v in vehicles:
        vehicle_vars = [
            x[t.request_id, v.vehicle_id]
            for t, v2 in feasible_pairs
            if v2.vehicle_id == v.vehicle_id
        ]
        if vehicle_vars:
            prob += pulp.lpSum(vehicle_vars) <= 1, f"OneTrip_V_{v.vehicle_id}"

    # Constraint 4 — each driver used at most once
    for d in drivers:
        driver_vars = [
            y[t.request_id, d.driver_id]
            for t, d2 in feasible_driver_pairs
            if d2.driver_id == d.driver_id
        ]
        if driver_vars:
            prob += pulp.lpSum(driver_vars) <= 1, f"OneTrip_D_{d.driver_id}"

    # Constraint 5 — vehicle and driver assignments must be consistent
    # If a trip is assigned a vehicle, it must also have a driver
    for t in trips:
        vehicle_vars = [
            x[t.request_id, v.vehicle_id]
            for t2, v in feasible_pairs
            if t2.request_id == t.request_id
        ]
        driver_vars = [
            y[t.request_id, d.driver_id]
            for t2, d in feasible_driver_pairs
            if t2.request_id == t.request_id
        ]
        if vehicle_vars and driver_vars:
            prob += (
                pulp.lpSum(vehicle_vars) == pulp.lpSum(driver_vars),
                f"VehicleDriverParity_{t.request_id}"
            )

    # Solve with time limit
    solver = pulp.PULP_CBC_CMD(
        timeLimit=SOLVER_TIME_LIMIT,
        msg=False,  # Suppress CBC output
    )
    prob.solve(solver)

    status = pulp.LpStatus[prob.status]

    if status not in ["Optimal", "Not Solved"]:
        return {"solution": {}, "score": 0.0, "status": status}

    # Extract solution
    solution = {}
    for t in trips:
        assigned_vehicle = next(
            (v.vehicle_id for t2, v in feasible_pairs
             if t2.request_id == t.request_id
             and pulp.value(x[t.request_id, v.vehicle_id]) == 1),
            None
        )
        assigned_driver = next(
            (d.driver_id for t2, d in feasible_driver_pairs
             if t2.request_id == t.request_id
             and pulp.value(y[t.request_id, d.driver_id]) == 1),
            None
        )
        if assigned_vehicle and assigned_driver:
            solution[t.request_id] = {
                "vehicle_id": assigned_vehicle,
                "driver_id":  assigned_driver,
            }

    score = pulp.value(prob.objective) or 0.0
    return {"solution": solution, "score": score, "status": status}


# ===========================================================================
# JUSTIFICATION JSON
# ===========================================================================

def _build_justification(
    solution: dict,
    trips: list[TripRequest],
    vehicles: list[Vehicle],
    drivers: list[Driver],
    current_solution: dict,
    trigger: str,
    score: float,
) -> dict:
    """
    Produces an auditable justification JSON explaining every assignment.

    Design reference:
      "Produces Auditable Justification JSON" (from design diagram)
      "Explainability" output — why each trip was assigned to each vehicle/driver.

    This is critical for government accountability — every allocation
    decision must be traceable and explainable to auditors.
    """
    assignments = []
    changes     = []

    for trip_id, assignment in solution.items():
        trip = next((t for t in trips if t.request_id == trip_id), None)
        if not trip:
            continue

        vehicle_id = assignment["vehicle_id"]
        driver_id  = assignment["driver_id"]

        vehicle = next((v for v in vehicles if v.vehicle_id == vehicle_id), None)
        driver  = next((d for d in drivers if d.driver_id == driver_id), None)

        if not vehicle or not driver:
            continue

        suitability = _get_suitability_score(trip, vehicle)
        priority    = trip.priority_score or 0.5
        readiness   = vehicle.readiness_score

        computed_score = (
            priority    * WEIGHT_PRIORITY +
            suitability * WEIGHT_SUITABILITY +
            readiness   * WEIGHT_READINESS
        )

        current = current_solution.get(trip_id, {})
        was_changed = (
            current.get("vehicle_id") != vehicle_id or
            current.get("driver_id") != driver_id
        )

        assignment_record = {
            "trip_id":          trip_id,
            "destination":      trip.destination,
            "vehicle_id":       vehicle_id,
            "vehicle_type":     vehicle.vehicle_type.value,
            "driver_id":        driver_id,
            "driver_name":      driver.name,
            "scores": {
                "priority_score":    round(priority, 4),
                "suitability_score": round(suitability, 4),
                "readiness_score":   round(readiness, 4),
                "composite_score":   round(computed_score, 4),
            },
            "terrain_hint":     trip.vehicle_hint or "sedan_ok",
            "was_reassigned":   was_changed,
            "justification": (
                f"Trip '{trip_id}' to '{trip.destination}' assigned to "
                f"{vehicle.vehicle_type.value} ({vehicle.registration_number}) "
                f"driven by {driver.name}. "
                f"Composite score: {round(computed_score, 4)} "
                f"(priority={round(priority, 4)}, "
                f"suitability={round(suitability, 4)}, "
                f"readiness={round(readiness, 4)}). "
                f"{'Reassigned from previous allocation.' if was_changed else 'No change from previous allocation.'}"
            ),
        }
        assignments.append(assignment_record)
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
            "priority":    WEIGHT_PRIORITY,
            "suitability": WEIGHT_SUITABILITY,
            "readiness":   WEIGHT_READINESS,
            "change_penalty": CHANGE_PENALTY,
        },
    }


# ===========================================================================
# HEURISTIC FALLBACK
# ===========================================================================

def _heuristic_fallback(
    trips: list[TripRequest],
    vehicles: list[Vehicle],
    drivers: list[Driver],
) -> dict:
    """
    Falls back to the heuristic allocation engine when PuLP is not available.

    Design reference:
      Graceful degradation — the system continues to function without PuLP.
      The heuristic engine is still sound; MILP just produces a better solution
      when multiple trips compete for the same resources.
    """
    solution = {}
    used_vehicles: set[str] = set()
    used_drivers:  set[str] = set()

    # Sort trips by priority score descending — serve highest priority first
    sorted_trips = sorted(
        trips,
        key=lambda t: t.priority_score or 0.0,
        reverse=True
    )

    for trip in sorted_trips:
        vehicle = next(
            (
                v for v in sorted(vehicles, key=lambda v: v.readiness_score, reverse=True)
                if v.vehicle_id not in used_vehicles
                and v.current_status == VehicleStatus.AVAILABLE
                and v.capacity >= trip.passengers
                and _vehicle_satisfies_hint(trip, v)
            ),
            None
        )
        driver = next(
            (
                d for d in sorted(drivers, key=lambda d: d.hours_driven_this_period)
                if d.driver_id not in used_drivers
                and d.status == DriverStatus.AVAILABLE
            ),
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


# ===========================================================================
# MAIN ENTRY POINT — CALLED BY DYNAMIC REALLOCATION ENGINE
# ===========================================================================

def solve(warm_start, trigger: str = "dynamic_event") -> dict:
    """
    Main entry point for the Optimization Engine.
    Called by the Dynamic Reallocation Engine via the stub replacement.

    Design reference:
      "MILP Optimization Engine (Warm-Start)" — Image 2
      Triggered by:
        A) Batch Solve — many trips for same day/vehicle type
        B) Dynamic Events — from Dynamic Reallocation Engine

    Args:
      warm_start: WarmStartInput from dynamic_reallocation_engine
      trigger: "batch" or "dynamic_event"

    Returns a dict with:
      - success (bool)
      - solution: dict mapping trip_id -> {vehicle_id, driver_id}
      - score: float
      - status: str (Optimal/Feasible/Heuristic)
      - justification: dict (auditable JSON)
      - changes_made: int
    """
    trips    = warm_start.pending_trips
    vehicles = warm_start.available_vehicles
    drivers  = warm_start.available_drivers
    current  = warm_start.current_solution

    if not trips:
        return {
            "success": True,
            "solution": {},
            "score": 0.0,
            "status": "NoTrips",
            "justification": {},
            "changes_made": 0,
            "message": "No pending trips to optimize.",
        }

    # Try MILP solver first, fall back to heuristic if unavailable
    if PULP_AVAILABLE:
        try:
            result = _solve_milp(trips, vehicles, drivers, current)
            solution = result["solution"]
            score    = result["score"]
            status   = result["status"]
        except Exception as e:
            # MILP failed — fall back to heuristic
            solution = _heuristic_fallback(trips, vehicles, drivers)
            score    = 0.0
            status   = f"HeuristicFallback (MILP error: {str(e)[:50]})"
    else:
        solution = _heuristic_fallback(trips, vehicles, drivers)
        score    = sum(
            (t.priority_score or 0.5) for t in trips
            if t.request_id in solution
        )
        status = "HeuristicFallback (PuLP not installed)"

    # Build auditable justification JSON
    justification = _build_justification(
        solution, trips, vehicles, drivers, current, trigger, score
    )

    changes_made = justification["changes_made"]

    return {
        "success":      True,
        "solution":     solution,
        "score":        score,
        "status":       status,
        "justification": justification,
        "changes_made": changes_made,
        "message": (
            f"Optimization complete. {len(solution)}/{len(trips)} trips assigned. "
            f"{changes_made} reassignment(s) made. Status: {status}."
        ),
    }


# ===========================================================================
# BATCH SOLVE TRIGGER
# ===========================================================================

def batch_solve(trip_date: datetime, vehicle_type_filter: Optional[str] = None) -> dict:
    """
    Batch Solve trigger — called when many trips for the same day need optimisation.

    Design reference:
      "Batch Solve — When many requests requiring the same vehicle type
       arrive for the same day."

    Args:
      trip_date: the date to optimise allocations for
      vehicle_type_filter: optional — only optimise trips needing this vehicle type

    This builds a WarmStartInput from current system state and calls solve().
    """
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    from fleet_management.engines.heuristic_allocation_engine import (
        VEHICLE_POOL, DRIVER_POOL
    )
    from fleet_management.engines.dynamic_reallocation_engine import (
        WarmStartInput, DisruptionType,
        _get_pending_trips, _get_available_vehicles,
        _get_available_drivers, _build_current_solution,
    )

    # Get all pending trips for the target date
    pending = [
        t for t in _get_pending_trips()
        if t.trip_date.date() == trip_date.date()
    ]

    # Apply vehicle type filter if specified
    if vehicle_type_filter:
        pending = [
            t for t in pending
            if t.vehicle_hint == vehicle_type_filter
        ]

    if not pending:
        return {
            "success": True,
            "message": f"No pending trips for {trip_date.date()} "
                       f"{'with hint ' + vehicle_type_filter if vehicle_type_filter else ''}.",
            "trips_optimized": 0,
        }

    available_vehicles = _get_available_vehicles()
    available_drivers  = _get_available_drivers()
    current_solution   = _build_current_solution(pending)

    warm_start = WarmStartInput(
        locked_trips=[], # Batch solve doesn't lock anything
        pending_trips=pending,
        available_vehicles=available_vehicles,
        available_drivers=available_drivers,
        current_solution=current_solution,
        disruption_type=DisruptionType.TRIP_CANCELLATION,  # Not a disruption
        triggered_at=datetime.now(),
    )

    result = solve(warm_start, trigger="batch")
    result["trips_optimized"] = len(pending)
    return result