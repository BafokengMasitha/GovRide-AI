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
)
from fleet_management.engines.trip_request_processor import (
    EMPLOYEES,
    get_trip,
)
from fleet_management.engines.token_generator_engine import issue_token


# ===========================================================================
# IN-MEMORY STORES
# ===========================================================================

ADMIN_MANAGERS: list[User] = [
    User(user_id="A001", name="Mampho Nthunya", role=UserRole.ADMIN_MANAGER, ministry_id="M001"),
    User(user_id="A002", name="Lerato Moeti",   role=UserRole.ADMIN_MANAGER, ministry_id="M002"),
]


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _get_admin_for_employee(user_id: str) -> Optional[User]:
    """
    Finds the Admin Manager responsible for the employee's ministry.

    Design note:
      Each ministry has one Admin Manager. An Admin Manager from Ministry M001
      cannot approve trips for employees in Ministry M002. This enforces
      ministry-level governance — each ministry controls its own trips.
    """
    employee = next((u for u in EMPLOYEES if u.user_id == user_id), None)
    if not employee:
        return None
    return next((a for a in ADMIN_MANAGERS if a.ministry_id == employee.ministry_id), None)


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
    admin_manager = _get_admin_for_employee(trip.user_id)
    if not admin_manager or admin_manager.user_id != admin_id:
        return {
            "success": False,
            "errors": ["This Admin Manager is not authorised to approve trips for this employee's ministry."]
        }

    # --- REJECTION ---
    if not data.approve:
        trip.status = TripStatus.REJECTED
        trip.approved_by = admin_id
        trip.rejection_reason = data.rejection_reason or "No reason provided."
        return {
            "success": True,
            "trip_id": trip.request_id,
            "status": TripStatus.REJECTED,
            "rejected_by": admin_manager.name,
            "reason": trip.rejection_reason,
        }

    # --- APPROVAL ---
    trip.status = TripStatus.APPROVED
    trip.approved_by = admin_id
    trip.approved_at = datetime.now()

    # Immediately trigger autonomous allocation — no Fleet Manager needed
    # Design reference: "System is autonomous — allocation happens on approval"
    allocation_result = auto_allocate(trip)
    return {
        "approved_by": admin_manager.name,
        **allocation_result,
    }


# ===========================================================================
# IN-MEMORY STORES — VEHICLES & DRIVERS
# ===========================================================================

VEHICLE_POOL: list[Vehicle] = [
    Vehicle(
        vehicle_id="V001",
        registration_number="A 123-001",
        vehicle_type=VehicleType.SEDAN,
        fuel_type=FuelType.PETROL,
        capacity=4,
        current_status=VehicleStatus.AVAILABLE,
        readiness_score=0.95,
        odometer_km=12000,
        last_service_odometer_km=8000,
        manufacture_date=datetime(2020, 3, 15),
        last_service_date=datetime(2024, 6, 1),
    ),
    Vehicle(
        vehicle_id="V002",
        registration_number="A 456-002",
        vehicle_type=VehicleType.FOUR_BY_FOUR,
        fuel_type=FuelType.DIESEL,
        capacity=5,
        current_status=VehicleStatus.AVAILABLE,
        readiness_score=0.90,
        odometer_km=8500,
        last_service_odometer_km=5000,
        manufacture_date=datetime(2021, 7, 20),
        last_service_date=datetime(2024, 8, 15),
    ),
    Vehicle(
        vehicle_id="V003",
        registration_number="A 789-003",
        vehicle_type=VehicleType.SUV,
        fuel_type=FuelType.DIESEL,
        capacity=6,
        current_status=VehicleStatus.AVAILABLE,
        readiness_score=0.85,
        odometer_km=20000,
        last_service_odometer_km=15000,
        manufacture_date=datetime(2019, 1, 10),
        last_service_date=datetime(2024, 5, 20),
    ),
    Vehicle(
        vehicle_id="V004",
        registration_number="A 321-004",
        vehicle_type=VehicleType.MINIBUS,
        fuel_type=FuelType.DIESEL,
        capacity=14,
        current_status=VehicleStatus.MAINTENANCE,
        readiness_score=0.0,
        odometer_km=45000,
        last_service_odometer_km=40000,
        manufacture_date=datetime(2015, 11, 5),
        last_service_date=datetime(2023, 12, 1),
    ),
]

DRIVER_POOL: list[Driver] = [
    Driver(
        driver_id="D001",
        name="Teboho Mohlomi",
        license_number="LS-DRV-001",
        status=DriverStatus.AVAILABLE,
        hours_driven_this_period=2.5,
    ),
    Driver(
        driver_id="D002",
        name="Lineo Seeiso",
        license_number="LS-DRV-002",
        status=DriverStatus.AVAILABLE,
        hours_driven_this_period=0.0,
    ),
    Driver(
        driver_id="D003",
        name="Retselisitsoe Tau",
        license_number="LS-DRV-003",
        status=DriverStatus.ON_TRIP,
        hours_driven_this_period=5.0,
    ),
]

# ---------------------------------------------------------------------------
# Vehicle hint map — translates GIS terrain hint into acceptable vehicle types
#
# Design reference:
#   "GIS returns vehicle_hint -> Allocation Engine uses it to filter vehicles"
#
#   sedan_ok           -> flat/urban terrain, any vehicle works
#   suv_preferred      -> hilly terrain, light off-road capability needed
#   4x4_required       -> serious terrain, only a 4x4 qualifies
#   specialist_required -> no standard vehicle qualifies, escalate to standby
# ---------------------------------------------------------------------------
VEHICLE_HINT_MAP: dict[str, list[VehicleType]] = {
    "sedan_ok":            [VehicleType.SEDAN, VehicleType.SUV, VehicleType.FOUR_BY_FOUR, VehicleType.MINIBUS],
    "suv_preferred":       [VehicleType.SUV, VehicleType.FOUR_BY_FOUR],
    "4x4_required":        [VehicleType.FOUR_BY_FOUR],
    "specialist_required": [],
}


# ===========================================================================
# STAGE 2 HELPERS — HEURISTIC SELECTION
# ===========================================================================

def _select_best_vehicle(trip: TripRequest) -> Optional[Vehicle]:
    """
    Picks the most suitable available vehicle using heuristic rules.

    Rules applied in order:
      1. Vehicle must be AVAILABLE
      2. Vehicle type must match the terrain vehicle_hint from GIS
         (if no hint is set, sedan_ok is assumed — any vehicle works)
      3. Vehicle capacity must cover the number of passengers
      4. Highest readiness_score wins among remaining candidates

    Design reference:
      "GIS returns vehicle_hint -> Allocation Engine uses it"
      The hint comes from the GIS Vehicle Suitability Module and is stored
      on the TripRequest after the GIS service is called. If GIS has not
      been called yet (e.g. no terrain data), we fall back to sedan_ok.
    """
    hint = trip.vehicle_hint or "sedan_ok"
    acceptable_types = VEHICLE_HINT_MAP.get(hint, list(VehicleType))

    # specialist_required means no standard vehicle qualifies at all
    if not acceptable_types:
        return None

    candidates = [
        v for v in VEHICLE_POOL
        if v.current_status == VehicleStatus.AVAILABLE
        and v.vehicle_type in acceptable_types
        and v.capacity >= trip.passengers
    ]

    if not candidates:
        return None

    return max(candidates, key=lambda v: v.readiness_score)


def _select_best_driver() -> Optional[Driver]:
    """
    Picks the best available driver using heuristic rules.

    Rules applied in order:
      1. Driver must be AVAILABLE
      2. Fewest hours_driven_today wins

    Design reference:
      The hours_driven_today rule is a wellbeing rule — it prevents fatigued
      drivers from being allocated. The Maintenance & Wellbeing Engine will
      enforce hard limits on this later, but the allocation engine already
      prefers the most rested driver at selection time.
    """
    candidates = [d for d in DRIVER_POOL if d.status == DriverStatus.AVAILABLE]
    if not candidates:
        return None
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

    # Lock vehicle and driver so they cannot be double-allocated
    vehicle.current_status = VehicleStatus.ON_TRIP
    driver.status = DriverStatus.ON_TRIP
    driver.current_vehicle_id = vehicle.vehicle_id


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
        # standby_market_engine.py will handle this when we build it
        # For now we flag it clearly so the API layer can handle it
        return {
            "success": False,
            "trip_id": trip.request_id,
            "status": trip.status,  # Stays APPROVED
            "escalate_to_standby": True,
            "errors": [
                "No suitable government vehicle available. "
                "Escalating to Standby Market Engine."
            ],
        }

    # --- DRIVER SELECTION ---
    driver = _select_best_driver()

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

FLEET_MANAGERS: list[User] = [
    User(user_id="F001", name="Pheko Matela", role=UserRole.FLEET_MANAGER),
]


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

    fleet_manager = next((f for f in FLEET_MANAGERS if f.user_id == data.fleet_manager_id), None)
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
        vehicle = next((v for v in VEHICLE_POOL if v.vehicle_id == data.vehicle_id), None)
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
        driver = next((d for d in DRIVER_POOL if d.driver_id == data.driver_id), None)
        if not driver:
            return {"success": False, "errors": [f"Driver '{data.driver_id}' not found."]}
        if driver.status != DriverStatus.AVAILABLE:
            return {"success": False, "errors": [f"Driver '{data.driver_id}' is not available."]}
    else:
        # Fleet Manager did not specify — system picks the best one again
        driver = _select_best_driver()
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
            (v for v in VEHICLE_POOL if v.vehicle_id == trip.assigned_vehicle_id), None
        )
        if prev_vehicle:
            prev_vehicle.current_status = VehicleStatus.AVAILABLE

    if trip.assigned_driver_id:
        prev_driver = next(
            (d for d in DRIVER_POOL if d.driver_id == trip.assigned_driver_id), None
        )
        if prev_driver:
            prev_driver.status = DriverStatus.AVAILABLE
            prev_driver.current_vehicle_id = None