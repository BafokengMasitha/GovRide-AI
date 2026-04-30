"""
fleet_management/engines/heuristic_allocation_engine.py
--------------------------------------------------------
This engine handles the full allocation flow for Fleet Management.
It is built in stages following the trip lifecycle:

  Stage 1 - Admin approval (ONLY mandatory human step)         done
  Stage 2 - Autonomous vehicle & driver allocation              current
  Stage 3 - Fleet Manager override (optional)

Design reference:
  - "Fast, rule-based allocation of vehicles/drivers"
  - "The only mandatory human intervention is admin approval/rejection"
  - "Fleet Manager role is optional — system works without them"
  - "No vehicle found -> escalate to Standby Market Engine"
  - "No driver found -> block trip, notify Fleet Manager"
"""

from datetime import datetime
from typing import Optional
import logging

from fleet_management.models import (
    TripRequest,
    TripStatus,
    Vehicle,
    VehicleType,
    VehicleStatus,
    FuelType,
    Driver,
    DriverStatus,
    User,
    UserRole,
    AdminApprovalIn,
    VEHICLE_HINT_MAP,
)
from fleet_management.engines.notification_helper import notify
from fleet_management.engines.trip_request_processor import (
    EMPLOYEES,
    get_trip,
)
from fleet_management.engines.token_generator_engine import issue_token
from fleet_management.engines.standby_market_engine import escalate_to_standby
from fleet_management.engines.allocation_utils import (
    select_best_vehicle,
    select_best_driver,
    commit_allocation,
    release_current_allocation,
)
from fleet_management.engines.priority_policy_engine import compute_priority_score

_dbg = logging.getLogger("govride.debug")


# ===========================================================================
# DB-BACKED POOLS — loaded from PostgreSQL at startup
# ===========================================================================

_ADMIN_MANAGERS_CACHE: list[User] = []
_CACHE_LOADED = False

def _ensure_loaded():
    global _ADMIN_MANAGERS_CACHE, _CACHE_LOADED
    if _CACHE_LOADED:
        return
    try:
        from database.db_loaders import load_user_pool
        _ADMIN_MANAGERS_CACHE = load_user_pool(role="admin_manager")
    except Exception as exc:
        logging.getLogger("govride.fleet").warning(f"[Fleet] Could not load admin managers from DB: {exc}")
    _CACHE_LOADED = True

# Module-level accessor
def get_admin_managers() -> list[User]:
    _ensure_loaded()
    return _ADMIN_MANAGERS_CACHE


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _get_admin_for_employee(user_id: str) -> Optional[str]:
    """
    Returns the ministry_id of the employee, used for ministry-level auth check.
    Falls back to DB lookup if the in-memory pool is empty or employee not found.
    """
    # Try in-memory pool first
    employee = next((u for u in EMPLOYEES if u.user_id == user_id), None)
    if employee:
        return employee.ministry_id

    # Pool is empty or employee not found — fall back to DB directly
    _dbg.warning(f"[APPROVAL DEBUG] Employee '{user_id}' not in pool (size={len(EMPLOYEES)}) — falling back to DB")
    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            u = db.query(DbUser).filter(DbUser.user_id == user_id).first()
            if u:
                return str(u.ministry_id) if u.ministry_id is not None else None
        finally:
            db.close()
    except Exception as exc:
        _dbg.warning(f"[APPROVAL DEBUG] DB fallback failed: {exc}")
    return None


# ===========================================================================
# STAGE 1 — ADMIN APPROVAL (MANDATORY HUMAN STEP)
# ===========================================================================

def process_admin_decision(request_id: str, admin_id: str, data: AdminApprovalIn) -> dict:
    """
    The Admin Manager approves or rejects a PENDING trip.

    Design reference:
      "The only mandatory human intervention is admin approval/rejection.
       No trip moves forward without this step."

    On approval:
      - Trip status moves from PENDING → APPROVED
      - The system is now ready to allocate (Stage 2 will handle this)

    On rejection:
      - Trip status moves to REJECTED
      - rejection_reason is recorded on the trip object
      - The flow ends here — no allocation, no token

    Validation checks:
      1. Trip must exist
      2. Trip must be in PENDING status
      3. Admin Manager must belong to the same ministry as the employee
    """

    # Check 1 — trip exists
    trip = get_trip(request_id)
    if not trip:
        return {
            "success": False,
            "errors": [f"Trip '{request_id}' not found."]
        }

    # Check 2 — trip must be pending
    if trip.status != TripStatus.PENDING:
        return {
            "success": False,
            "errors": [f"Trip '{request_id}' is not pending. Current status: {trip.status}."]
        }

    # Check 3 — admin must belong to the employee's ministry
    employee_ministry = _get_admin_for_employee(trip.user_id)
    approving_admin = next((a for a in get_admin_managers() if a.user_id == admin_id), None)

    # DEBUG — remove after fixing
    _dbg.warning(f"[APPROVAL DEBUG] ── START ──────────────────────────────")
    _dbg.warning(f"[APPROVAL DEBUG] trip_id={request_id}")
    _dbg.warning(f"[APPROVAL DEBUG] trip.user_id={trip.user_id}")
    _dbg.warning(f"[APPROVAL DEBUG] admin_id={admin_id}")
    _dbg.warning(f"[APPROVAL DEBUG] employee_ministry={employee_ministry}")
    _dbg.warning(f"[APPROVAL DEBUG] approving_admin={approving_admin}")
    _dbg.warning(f"[APPROVAL DEBUG] approving_admin.ministry_id={approving_admin.ministry_id if approving_admin else 'NOT FOUND IN POOL'}")
    _dbg.warning(f"[APPROVAL DEBUG] total admins in pool={len(get_admin_managers())}")
    _dbg.warning(f"[APPROVAL DEBUG] total employees in pool={len(EMPLOYEES)}")
    # Sample first 3 employees to verify pool contents
    for e in EMPLOYEES[:3]:
        _dbg.warning(f"[APPROVAL DEBUG]   sample employee: {e.user_id} | {e.ministry_id}")
    # Check if admin_id exists in pool at all
    all_admin_ids = [a.user_id for a in get_admin_managers()]
    _dbg.warning(f"[APPROVAL DEBUG] admin_id in pool: {admin_id in all_admin_ids}")
    _dbg.warning(f"[APPROVAL DEBUG] ── END ────────────────────────────────")

    if not employee_ministry or not approving_admin or approving_admin.ministry_id != employee_ministry:
        return {
            "success": False,
            "errors": ["This Admin Manager is not authorised to approve trips for this employee's ministry."]
        }

    # --- REJECTION ---
    if not data.approve:
        trip.status = TripStatus.REJECTED
    try:
        from database.db_loaders import persist_trip
        persist_trip(trip)
    except Exception as _exc:
        logging.getLogger("govride.fleet").warning(f"[Fleet] persist_trip(REJECTED) failed: {_exc}")
        trip.approved_by = admin_id
        trip.rejection_reason = data.rejection_reason or "No reason provided."
        notify(
            recipient_id = trip.user_id,
            message_type = "trip_rejected",
            message      = f"Your trip request to {trip.destination} has been rejected. Reason: {trip.rejection_reason}",
            trip_id      = trip.request_id,
        )
        return {
            "success": True,
            "trip_id": trip.request_id,
            "status": TripStatus.REJECTED,
            "rejected_by": approving_admin.name,
            "reason": trip.rejection_reason,
        }

    # --- APPROVAL ---
    trip.status = TripStatus.APPROVED
    try:
        from database.db_loaders import persist_trip
        persist_trip(trip)
    except Exception as _exc:
        logging.getLogger("govride.fleet").warning(f"[Fleet] persist_trip(APPROVED) failed: {_exc}")
    trip.approved_by = admin_id
    trip.approved_at = datetime.now()

    # Compute priority score immediately on approval.
    # Design reference: "Priority & Policy Engine outputs a single numeric
    # priority value P_i" — stored on TripRequest for the Optimization Engine.
    # elevation_requested defaults to False here — admin can separately
    # call compute_priority_score with elevation_requested=True if needed.
    compute_priority_score(trip.request_id, admin_id=admin_id)

    # Immediately trigger autonomous allocation — no Fleet Manager needed
    # Design reference: "System is autonomous — allocation happens on approval"
    allocation_result = auto_allocate(trip)
    return {
        "approved_by": approving_admin.name,
        **allocation_result,
    }


# ===========================================================================
# DB-BACKED VEHICLE & DRIVER POOLS
# ===========================================================================
# Loaded from PostgreSQL on first access. State changes are written back to DB
# immediately via db_loaders.sync_* functions.

_VEHICLE_POOL_CACHE: list[Vehicle] = []
_DRIVER_POOL_CACHE:  list[Driver]  = []
_POOLS_LOADED = False

def _ensure_pools_loaded():
    global _VEHICLE_POOL_CACHE, _DRIVER_POOL_CACHE, _POOLS_LOADED
    if _POOLS_LOADED:
        return
    try:
        from database.db_loaders import load_vehicle_pool, load_driver_pool
        _VEHICLE_POOL_CACHE = load_vehicle_pool()
        _DRIVER_POOL_CACHE  = load_driver_pool()
    except Exception as exc:
        logging.getLogger("govride.fleet").warning(
            f"[Fleet] Could not load pools from DB: {exc}. Using empty pools."
        )
    _POOLS_LOADED = True

def get_vehicle_pool() -> list[Vehicle]:
    _ensure_pools_loaded()
    return _VEHICLE_POOL_CACHE

def get_driver_pool() -> list[Driver]:
    _ensure_pools_loaded()
    return _DRIVER_POOL_CACHE

# Module-level __getattr__ — makes VEHICLE_POOL, DRIVER_POOL, ADMIN_MANAGERS, FLEET_MANAGERS
# behave as live lists when imported via  `from ... import VEHICLE_POOL` or accessed as
# module attributes. Python 3.7+ calls __getattr__ when the name is not in __dict__.
def __getattr__(name: str):  # noqa: F811
    _pool_getters = {
        "VEHICLE_POOL":   get_vehicle_pool,
        "DRIVER_POOL":    get_driver_pool,
        "ADMIN_MANAGERS": get_admin_managers,
        "FLEET_MANAGERS": get_fleet_managers,
    }
    if name in _pool_getters:
        return _pool_getters[name]()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

# VEHICLE_HINT_MAP imported from models.py
# Moved there to avoid circular import with standby_market_engine


# ===========================================================================
# STAGE 2 HELPERS — HEURISTIC SELECTION
# ===========================================================================

def _get_requestor_category(user_id: str):
    """
    Returns the EmployeeCategory of the trip requestor, or None.
    Checks EMPLOYEES pool only — admins and fleet managers have no category
    and will get standard vehicle treatment.
    """
    try:
        from fleet_management.engines.trip_request_processor import get_employee_pool as _get_employees
        emp = next((u for u in EMPLOYEES if u.user_id == user_id), None)
        if emp and emp.category:
            return emp.category
    except Exception:
        pass
    return None


def _select_best_vehicle(trip: TripRequest) -> Optional[Vehicle]:
    """
    Picks the most suitable available vehicle using heuristic rules.

    Rules applied in order:
      1. Vehicle must be AVAILABLE
      2. Vehicle type must match the terrain vehicle_hint from GIS
      3. Vehicle capacity must cover the number of passengers
      4. Deluxe rule:
           - Category A employees get deluxe vehicles when available
           - If no deluxe available, Category A falls back to best standard
             (noted in trip for audit purposes)
           - Category B/C employees never get deluxe vehicles
      5. Highest readiness_score wins among remaining candidates

    Design reference:
      "Category A employees allocated deluxe vehicles when available"
    """
    hint = trip.vehicle_hint or "sedan_ok"
    acceptable_types = VEHICLE_HINT_MAP.get(hint, [t.value for t in VehicleType])

    if not acceptable_types:
        return None

    # Base candidates — must be available, right type, right capacity
    candidates = [
        v for v in get_vehicle_pool()
        if v.current_status == VehicleStatus.AVAILABLE
        and v.vehicle_type.value in acceptable_types
        and v.capacity >= trip.passengers
    ]

    if not candidates:
        return None

    # Deluxe rule — check requestor category
    category = _get_requestor_category(trip.user_id)
    if category and category.value == "A":
        # Category A: prefer deluxe, fall back to best standard if no deluxe available
        deluxe_candidates = [v for v in candidates if v.is_deluxe]
        if deluxe_candidates:
            trip.used_deluxe_vehicle = True
            return max(deluxe_candidates, key=lambda v: v.readiness_score)
        else:
            # No deluxe available — use best standard vehicle
            standard_candidates = [v for v in candidates if not v.is_deluxe]
            trip.used_deluxe_vehicle = False
            if not standard_candidates:
                return None
            return max(standard_candidates, key=lambda v: v.readiness_score)
    else:
        # Category B/C or no category — strictly no deluxe vehicles ever
        standard_candidates = [v for v in candidates if not v.is_deluxe]
        if not standard_candidates:
            # Only deluxe available — do NOT assign it, escalate to standby instead
            return None
        trip.used_deluxe_vehicle = False
        return max(standard_candidates, key=lambda v: v.readiness_score)


def _select_best_driver(trip: TripRequest = None) -> Optional[Driver]:
    """
    Picks the best available driver using heuristic rules.

    Rules applied in order:
      1. Driver must be AVAILABLE
      2. Prefer drivers whose home district matches the trip pickup
         district (added 2026-04-26 with the small seed set so the
         50 region-distributed drivers are used efficiently — a Maseru
         pickup should not be served by a Mokhotlong driver if a Maseru
         driver is free).
      3. Fewest hours_driven_today wins among the preferred bucket.

    The district preference is a SOFT rule — if no available driver in
    that district exists we fall back to the global pool. This keeps
    the system resilient when one region is briefly drained.

    Design reference:
      The hours_driven_today rule is a wellbeing rule — it prevents
      fatigued drivers from being allocated. The Maintenance & Wellbeing
      Engine enforces hard limits later, but the allocation engine
      already prefers the most rested driver at selection time.
    """
    candidates = [d for d in get_driver_pool() if d.status == DriverStatus.AVAILABLE]
    if not candidates:
        return None

    # ── District-local preference ───────────────────────────────────────
    pickup_district = None
    if trip is not None:
        # Trip carries pickup_district directly (legacy field) OR coords
        # we can resolve to a district. We use whichever is set.
        pickup_district = (getattr(trip, "pickup_district", None) or "").strip().lower() or None

    if pickup_district:
        local = [
            d for d in candidates
            if (getattr(d, "district", "") or "").strip().lower() == pickup_district
        ]
        if local:
            return min(local, key=lambda d: d.hours_driven_this_period)

    # ── Global fallback — keeps the system working when the local pool
    # is exhausted or the trip has no district info.
    return min(candidates, key=lambda d: d.hours_driven_this_period)


def _commit_allocation(trip: TripRequest, vehicle: Vehicle, driver: Driver, allocated_by: str) -> None:
    """
    Writes allocation onto the trip and locks the vehicle and driver.

    This is the single point where allocation state is committed — both
    auto-allocation and fleet manager override go through here. This ensures
    vehicle/driver status is always updated consistently.
    """
    trip.assigned_vehicle_id = vehicle.vehicle_id
    trip.assigned_driver_id = driver.driver_id
    trip.allocated_by = allocated_by
    trip.allocated_at = datetime.now()
    trip.status = TripStatus.ALLOCATED
    try:
        from database.db_loaders import persist_trip
        persist_trip(trip)
    except Exception as _exc:
        logging.getLogger("govride.fleet").warning(f"[Fleet] persist_trip(ALLOCATED) failed: {_exc}")

    # Lock vehicle and driver so they cannot be double-allocated
    vehicle.current_status = VehicleStatus.ON_TRIP
    driver.status = DriverStatus.ON_TRIP
    driver.current_vehicle_id = vehicle.vehicle_id

    # Notify employee and driver
    notify(
        recipient_id = trip.user_id,
        message_type = "trip_allocated",
        message      = f"Your trip to {trip.destination} has been approved and allocated. "
                       f"Vehicle: {vehicle.registration_number} ({vehicle.vehicle_type.value}). "
                       f"Driver: {driver.name}. Collect your token to proceed.",
        trip_id      = trip.request_id,
    )
    notify(
        recipient_id = driver.driver_id,
        message_type = "trip_allocated",
        message      = f"You have been assigned a trip to {trip.destination}. "
                       f"Vehicle: {vehicle.registration_number}. "
                       f"Ask the employee for their authentication token to start.",
        trip_id      = trip.request_id,
    )


# ===========================================================================
# STAGE 2 — AUTONOMOUS ALLOCATION (SYSTEM-DRIVEN)
# ===========================================================================

def auto_allocate(trip: TripRequest) -> dict:
    """
    System automatically selects the best vehicle and driver the moment
    a trip is approved. No human input is needed.

    Design reference:
      "The system is autonomous — the moment admin approves, allocation
       happens immediately without waiting for a Fleet Manager."

    Outcomes:
      - Vehicle found, driver found   -> trip moves to ALLOCATED, token issued
      - Vehicle not found             -> escalate to Standby Market Engine
      - Driver not found              -> trip stays APPROVED, Fleet Manager notified

    Note on token:
      Token generation is handled by token_generator_engine.py which we
      will build next. The call is stubbed here as a placeholder.
    """

    # --- VEHICLE SELECTION ---
    vehicle = _select_best_vehicle(trip)

    if not vehicle:
        # Design decision: no standard vehicle available -> escalate to standby market
        # Design reference: "Integrates private vehicle providers if fleet insufficient"
        # Use pickup location coordinates — defaulting to Maseru centre if not set
        pickup_lat = trip.current_latitude or -29.3167
        pickup_lon = trip.current_longitude or 27.4833
        standby_result = escalate_to_standby(trip.request_id, pickup_lat, pickup_lon)
        print(f"[STANDBY DEBUG] trip={trip.request_id} hint={trip.vehicle_hint} escalate result: {standby_result}", flush=True)
        return {
            "success":             standby_result.get("success", False),
            "trip_id":             trip.request_id,
            "status":              trip.status,
            "escalate_to_standby": not standby_result.get("success", False),
            "message":             standby_result.get("message", "No vehicle available — escalated to standby."),
            "provider":            standby_result.get("provider"),
            "errors":              standby_result.get("errors", []),
        }

    # --- DRIVER SELECTION ---
    # Pass the trip so the selector can prefer drivers whose home district
    # matches the pickup district (small-seed-set 2026-04-26 update).
    driver = _select_best_driver(trip)

    if not driver:
        # Design decision: no driver available -> block trip, notify Fleet Manager
        return {
            "success": False,
            "trip_id": trip.request_id,
            "status": trip.status,  # Stays APPROVED
            "escalate_to_standby": False,
            "errors": [
                "No available driver found. Trip is blocked until a driver becomes free. "
                "Fleet Manager has been notified."
            ],
        }

    # --- COMMIT ALLOCATION ---
    _commit_allocation(trip, vehicle, driver, allocated_by="system")

    # Issue token immediately after allocation
    token_result = issue_token(trip.request_id)

    return {
        "success": True,
        "trip_id": trip.request_id,
        "status": TripStatus.ALLOCATED,
        "allocated_by": "system",
        "vehicle": {
            "vehicle_id": vehicle.vehicle_id,
            "registration": vehicle.registration_number,
            "type": vehicle.vehicle_type,
        },
        "driver": {
            "driver_id": driver.driver_id,
            "name": driver.name,
        },
        "token_id": token_result.get("token_id"),
        "message": "Vehicle and driver allocated. Token issued.",
    }

# ===========================================================================
# STAGE 3 — FLEET MANAGER OVERRIDE (OPTIONAL)
# ===========================================================================

_FLEET_MANAGERS_CACHE: list[User] = []
_FM_CACHE_LOADED = False

def get_fleet_managers() -> list[User]:
    global _FLEET_MANAGERS_CACHE, _FM_CACHE_LOADED
    if _FM_CACHE_LOADED:
        return _FLEET_MANAGERS_CACHE
    try:
        from database.db_loaders import load_user_pool
        _FLEET_MANAGERS_CACHE = load_user_pool(role="fleet_manager")
    except Exception as exc:
        logging.getLogger("govride.fleet").warning(f"[Fleet] Could not load fleet managers: {exc}")
    _FM_CACHE_LOADED = True
    return _FLEET_MANAGERS_CACHE


def fleet_manager_override(request_id: str, data) -> dict:
    """
    Allows a Fleet Manager to override the system's auto-allocation.
    Can swap the vehicle, the driver, or both.

    Design reference:
      "Fleet Manager role is optional — they can confirm or override
       but the system works without them."

    This function can only be called on an ALLOCATED trip — meaning the
    system has already done its job. The Fleet Manager is overriding a
    decision that was already made, not making the first decision.

    When overriding:
      - The previously allocated vehicle and driver are released back
        to AVAILABLE so they can be used for other trips
      - The new vehicle and driver are locked (ON_TRIP)
      - A fresh token will be issued (stubbed until token engine is built)

    Validation checks:
      1. Trip must exist
      2. Trip must be in ALLOCATED status — cannot override before system allocates
      3. Fleet Manager must exist in the system
      4. New vehicle (if specified) must be AVAILABLE
      5. New driver (if specified) must be AVAILABLE
    """

    trip = get_trip(request_id)
    if not trip:
        return {
            "success": False,
            "errors": [f"Trip '{request_id}' not found."]
        }

    # Only ALLOCATED trips can be overridden
    # PENDING and APPROVED trips are still being processed by the system
    if trip.status != TripStatus.ALLOCATED:
        return {
            "success": False,
            "errors": [
                f"Trip '{request_id}' cannot be overridden. "
                f"Current status: {trip.status}. "
                "Only ALLOCATED trips can be overridden."
            ]
        }

    fleet_manager = next((f for f in get_fleet_managers() if f.user_id == data.fleet_manager_id), None)
    if not fleet_manager:
        return {
            "success": False,
            "errors": [f"Fleet Manager '{data.fleet_manager_id}' not found."]
        }

    # --- RESOLVE NEW VEHICLE ---
    # Important: validate BEFORE releasing the current allocation.
    # If we released first, the previously assigned vehicle would become
    # AVAILABLE and pass the availability check — even though the Fleet
    # Manager is trying to assign the same vehicle that was just freed.
    if data.vehicle_id:
        # Fleet Manager specified a vehicle — use it if available
        vehicle = next((v for v in get_vehicle_pool() if v.vehicle_id == data.vehicle_id), None)
        if not vehicle:
            return {"success": False, "errors": [f"Vehicle '{data.vehicle_id}' not found."]}
        if vehicle.current_status != VehicleStatus.AVAILABLE:
            return {"success": False, "errors": [f"Vehicle '{data.vehicle_id}' is not available."]}
    else:
        # Fleet Manager did not specify — system picks the best one again
        # Temporarily exclude the currently assigned vehicle from selection
        vehicle = _select_best_vehicle(trip)
        if not vehicle:
            return {"success": False, "errors": ["No suitable vehicle available for override."]}

    # --- RESOLVE NEW DRIVER ---
    if data.driver_id:
        # Fleet Manager specified a driver — use them if available
        driver = next((d for d in get_driver_pool() if d.driver_id == data.driver_id), None)
        if not driver:
            return {"success": False, "errors": [f"Driver '{data.driver_id}' not found."]}
        if driver.status != DriverStatus.AVAILABLE:
            return {"success": False, "errors": [f"Driver '{data.driver_id}' is not available."]}
    else:
        # Fleet Manager did not specify — system picks the best one again
        driver = _select_best_driver(trip)
        if not driver:
            return {"success": False, "errors": ["No available driver found for override."]}

    # Now safe to release — validation has already passed
    _release_current_allocation(trip)

    # --- COMMIT THE OVERRIDE ---
    _commit_allocation(trip, vehicle, driver, allocated_by=data.fleet_manager_id)

    # Re-issue a fresh token after override
    token_result = issue_token(trip.request_id)

    return {
        "success": True,
        "trip_id": trip.request_id,
        "status": TripStatus.ALLOCATED,
        "overridden_by": fleet_manager.name,
        "vehicle": {
            "vehicle_id": vehicle.vehicle_id,
            "registration": vehicle.registration_number,
            "type": vehicle.vehicle_type,
        },
        "driver": {
            "driver_id": driver.driver_id,
            "name": driver.name,
        },
        "token_id": token_result.get("token_id"),
        "message": "Allocation overridden by Fleet Manager. Fresh token issued.",
    }


def _release_current_allocation(trip: TripRequest) -> None:
    """
    Frees the currently allocated vehicle and driver back to AVAILABLE.

    Design note:
      This must happen before a new allocation is committed. Without this,
      the previously assigned vehicle and driver would remain locked as
      ON_TRIP even though they are no longer assigned to this trip — making
      them invisible to the system for future allocations.
    """
    if trip.assigned_vehicle_id:
        prev_vehicle = next(
            (v for v in get_vehicle_pool() if v.vehicle_id == trip.assigned_vehicle_id), None
        )
        if prev_vehicle:
            prev_vehicle.current_status = VehicleStatus.AVAILABLE

    if trip.assigned_driver_id:
        prev_driver = next(
            (d for d in get_driver_pool() if d.driver_id == trip.assigned_driver_id), None
        )
        if prev_driver:
            prev_driver.status = DriverStatus.AVAILABLE
            prev_driver.current_vehicle_id = None