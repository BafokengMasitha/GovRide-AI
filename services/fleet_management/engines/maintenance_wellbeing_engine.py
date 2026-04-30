"""
fleet_management/engines/maintenance_wellbeing_engine.py
---------------------------------------------------------
Responsible for:
  1. Monitoring vehicles against the 10,000km service threshold
     - Warning at 8,000km (80% of threshold)
     - Auto-lock at 10,000km (hard limit — no override)
  2. Monitoring drivers against the 60-hour biweekly limit
     - Warning at 50 hours (83% of limit)
     - Hard suspension at 60 hours (already enforced by state manager)
  3. Running a full fleet health check across all vehicles and drivers
  4. Providing a maintenance schedule — vehicles approaching or past threshold

Design reference:
  - "Locks vehicles, tracks driver hours, enforces safety"
  - Two-stage approach: warn first, auto-lock at hard limit
  - Reference: Jardine et al. (Maintenance, Replacement and Reliability, 2006)
  - Reference: UK Government Fleet Management Guidelines
  - Government accountability principle: automatic lock creates auditable trail —
    the system locked it, not a person's judgment

Thresholds:
  Vehicle service warning  : 8,000km since last service  (80% of 10,000km interval)
  Vehicle service hard lock: 10,000km since last service (100% — AUTO MAINTENANCE)
  Driver hours warning     : 50 hours in biweekly period (83% of 60hr limit)
  Driver hours hard limit  : 60 hours — AUTO SUSPENSION (enforced by state manager)
"""

from datetime import datetime
from fleet_management.models import (
    Vehicle,
    VehicleStatus,
    Driver,
    DriverStatus,
)
from fleet_management.engines.heuristic_allocation_engine import (
    VEHICLE_POOL,
    DRIVER_POOL,
)
from fleet_management.engines.driver_vehicle_state_manager import (
    SERVICE_INTERVAL_KM,
    MAX_DRIVER_HOURS_BIWEEKLY,
    compute_vehicle_readiness,
)


# ===========================================================================
# THRESHOLDS
# ===========================================================================

VEHICLE_WARNING_KM      = SERVICE_INTERVAL_KM * 0.80   # 8,000km — warn Fleet Manager
VEHICLE_LOCK_KM         = SERVICE_INTERVAL_KM * 1.00   # 10,000km — auto-lock
DRIVER_WARNING_HOURS    = MAX_DRIVER_HOURS_BIWEEKLY * 0.833  # 50hrs — warn Fleet Manager
DRIVER_HARD_LIMIT_HOURS = MAX_DRIVER_HOURS_BIWEEKLY          # 60hrs — auto-suspend


# ===========================================================================
# VEHICLE MAINTENANCE ENFORCEMENT
# ===========================================================================

def check_vehicle_maintenance(vehicle: Vehicle) -> dict:
    """
    Checks a single vehicle against the service threshold.

    Design reference:
      Two-stage approach (Jardine et al., 2006 / UK Gov Fleet Guidelines):
        Stage 1 — WARNING at 8,000km: vehicle flagged, Fleet Manager notified
        Stage 2 — HARD LOCK at 10,000km: system sets status to MAINTENANCE,
                  vehicle cannot be allocated until serviced

    The hard lock is unconditional — no Fleet Manager can override it.
    This is a deliberate governance design for a government fleet where
    accountability and audit trails are critical.

    Returns a dict describing the vehicle's maintenance status:
      - status: "ok" | "warning" | "locked"
      - km_since_service: float
      - action_taken: bool (True if vehicle was locked by this call)
      - message: str
    """
    km_since_service = vehicle.odometer_km - vehicle.last_service_odometer_km

    # --- ALREADY LOCKED (by disruption or manual lock) ---
    if vehicle.current_status == VehicleStatus.MAINTENANCE and km_since_service < VEHICLE_LOCK_KM:
        return {
            "vehicle_id":      vehicle.vehicle_id,
            "registration":    vehicle.registration_number,
            "status":          "locked",
            "km_since_service": round(km_since_service, 2),
            "km_until_service": round(max(0.0, VEHICLE_LOCK_KM - km_since_service), 2),
            "action_taken":    False,
            "message": (
                f"Vehicle {vehicle.registration_number} is currently locked for maintenance "
                f"(disruption or manual lock). Complete the maintenance task to restore availability."
            ),
        }

    # --- HARD LOCK (10,000km) ---
    if km_since_service >= VEHICLE_LOCK_KM:
        action_taken = vehicle.current_status != VehicleStatus.MAINTENANCE

        # Lock the vehicle unconditionally
        vehicle.current_status = VehicleStatus.MAINTENANCE
        vehicle.readiness_score = compute_vehicle_readiness(vehicle)

        return {
            "vehicle_id": vehicle.vehicle_id,
            "registration": vehicle.registration_number,
            "status": "locked",
            "km_since_service": round(km_since_service, 2),
            "km_until_service": 0,
            "action_taken": action_taken,
            "message": (
                f"Vehicle {vehicle.registration_number} has been automatically locked "
                f"for maintenance. {round(km_since_service)}km since last service — "
                f"service interval of {SERVICE_INTERVAL_KM}km exceeded. "
                "Vehicle cannot be allocated until serviced."
            ),
        }

    # --- WARNING (8,000km) ---
    if km_since_service >= VEHICLE_WARNING_KM:
        km_remaining = VEHICLE_LOCK_KM - km_since_service
        return {
            "vehicle_id": vehicle.vehicle_id,
            "registration": vehicle.registration_number,
            "status": "warning",
            "km_since_service": round(km_since_service, 2),
            "km_until_service": round(km_remaining, 2),
            "action_taken": False,
            "message": (
                f"Vehicle {vehicle.registration_number} is approaching its service interval. "
                f"{round(km_since_service)}km since last service — "
                f"{round(km_remaining)}km remaining before auto-lock. "
                "Schedule a service soon."
            ),
        }

    # --- OK ---
    km_remaining = VEHICLE_LOCK_KM - km_since_service
    return {
        "vehicle_id": vehicle.vehicle_id,
        "registration": vehicle.registration_number,
        "status": "ok",
        "km_since_service": round(km_since_service, 2),
        "km_until_service": round(km_remaining, 2),
        "action_taken": False,
        "message": (
            f"Vehicle {vehicle.registration_number} is within service limits. "
            f"{round(km_remaining)}km remaining before service is due."
        ),
    }


def run_vehicle_maintenance_check() -> dict:
    """
    Runs maintenance check across the entire vehicle pool.
    Should be called at the start of each day or after any trip completes.

    Returns a summary with:
      - locked: vehicles that were auto-locked (require immediate service)
      - warnings: vehicles approaching the threshold
      - ok: vehicles within safe limits
    """
    locked   = []
    warnings = []
    ok       = []

    for vehicle in VEHICLE_POOL:
        result = check_vehicle_maintenance(vehicle)
        if result["status"] == "locked":
            locked.append(result)
        elif result["status"] == "warning":
            warnings.append(result)
        else:
            ok.append(result)

    return {
        "success": True,
        "checked_at": datetime.now(),
        "total_vehicles": len(VEHICLE_POOL),
        "locked": locked,
        "warnings": warnings,
        "ok": ok,
        "summary": (
            f"{len(locked)} vehicle(s) locked for maintenance, "
            f"{len(warnings)} warning(s), "
            f"{len(ok)} vehicle(s) ok."
        ),
    }


# ===========================================================================
# DRIVER WELLBEING ENFORCEMENT
# ===========================================================================

def check_driver_wellbeing(driver: Driver) -> dict:
    """
    Checks a single driver against the biweekly hours limit.

    Design reference:
      EU Drivers Hours Regulation (EC) No 561/2006 — max 60hrs/14 days.
      Two-stage approach mirrors vehicle maintenance:
        Stage 1 — WARNING at 50 hours: Fleet Manager notified
        Stage 2 — HARD SUSPENSION at 60 hours: driver suspended,
                  cannot be allocated until hours reset

    The state manager already suspends drivers at 60hrs via update_driver_hours().
    This function provides the warning stage and surfaces the current status
    clearly for the Fleet Manager dashboard.

    Returns a dict describing the driver's wellbeing status:
      - status: "ok" | "warning" | "suspended"
      - hours_driven_this_period: float
      - hours_remaining: float
      - action_taken: bool (True if driver was suspended by this call)
    """
    hours = driver.hours_driven_this_period
    hours_remaining = max(0.0, DRIVER_HARD_LIMIT_HOURS - hours)

    # --- HARD SUSPENSION (60 hours) ---
    if hours >= DRIVER_HARD_LIMIT_HOURS:
        action_taken = driver.status != DriverStatus.SUSPENDED
        driver.status = DriverStatus.SUSPENDED

        return {
            "driver_id": driver.driver_id,
            "name": driver.name,
            "status": "suspended",
            "hours_driven_this_period": round(hours, 2),
            "hours_remaining": 0.0,
            "action_taken": action_taken,
            "message": (
                f"Driver {driver.name} has been suspended. "
                f"{round(hours, 1)} hours driven this period — "
                f"EU limit of {DRIVER_HARD_LIMIT_HOURS}hrs exceeded. "
                "Driver cannot be allocated until hours reset."
            ),
        }

    # --- WARNING (50 hours) ---
    if hours >= DRIVER_WARNING_HOURS:
        return {
            "driver_id": driver.driver_id,
            "name": driver.name,
            "status": "warning",
            "hours_driven_this_period": round(hours, 2),
            "hours_remaining": round(hours_remaining, 2),
            "action_taken": False,
            "message": (
                f"Driver {driver.name} is approaching the biweekly hours limit. "
                f"{round(hours, 1)} hours driven — "
                f"{round(hours_remaining, 1)} hours remaining before suspension. "
                "Consider resting this driver."
            ),
        }

    # --- OK ---
    return {
        "driver_id": driver.driver_id,
        "name": driver.name,
        "status": "ok",
        "hours_driven_this_period": round(hours, 2),
        "hours_remaining": round(hours_remaining, 2),
        "action_taken": False,
        "message": (
            f"Driver {driver.name} is within hours limits. "
            f"{round(hours_remaining, 1)} hours remaining this period."
        ),
    }


def run_driver_wellbeing_check() -> dict:
    """
    Runs wellbeing check across the entire driver pool.
    Should be called at the start of each day or after any trip completes.

    Returns a summary with:
      - suspended: drivers who are at or over the hours limit
      - warnings: drivers approaching the limit
      - ok: drivers within safe limits
    """
    suspended = []
    warnings  = []
    ok        = []

    for driver in DRIVER_POOL:
        result = check_driver_wellbeing(driver)
        if result["status"] == "suspended":
            suspended.append(result)
        elif result["status"] == "warning":
            warnings.append(result)
        else:
            ok.append(result)

    return {
        "success": True,
        "checked_at": datetime.now(),
        "total_drivers": len(DRIVER_POOL),
        "suspended": suspended,
        "warnings": warnings,
        "ok": ok,
        "summary": (
            f"{len(suspended)} driver(s) suspended, "
            f"{len(warnings)} warning(s), "
            f"{len(ok)} driver(s) ok."
        ),
    }


# ===========================================================================
# FULL FLEET HEALTH CHECK
# ===========================================================================

def run_full_fleet_health_check() -> dict:
    """
    Runs both vehicle maintenance and driver wellbeing checks together.
    Returns a unified health report for the Fleet Manager dashboard.

    Design reference:
      "Enforces safety" — this is the single function that should be called
      at the start of each operational day to ensure the fleet is safe
      before any trips are allocated.
    """
    vehicle_report = run_vehicle_maintenance_check()
    driver_report  = run_driver_wellbeing_check()

    fleet_ready = (
        len(vehicle_report["locked"]) == 0 and
        len(driver_report["suspended"]) == 0
    )

    return {
        "success": True,
        "checked_at": datetime.now(),
        "fleet_ready": fleet_ready,
        "vehicles": vehicle_report,
        "drivers": driver_report,
        "summary": (
            f"Fleet health check complete. "
            f"Vehicles: {vehicle_report['summary']} "
            f"Drivers: {driver_report['summary']}"
        ),
    }


# ===========================================================================
# MAINTENANCE SCHEDULE
# ===========================================================================

def get_maintenance_schedule() -> list[dict]:
    """
    Returns a prioritised list of vehicles that need attention,
    ordered by urgency (most overdue first).

    Used by the Fleet Manager to plan upcoming services.
    Includes both locked vehicles (immediate) and warning vehicles (upcoming).
    """
    schedule = []

    for vehicle in VEHICLE_POOL:
        km_since_service = vehicle.odometer_km - vehicle.last_service_odometer_km
        km_remaining = VEHICLE_LOCK_KM - km_since_service

        if km_since_service >= VEHICLE_WARNING_KM:
            schedule.append({
                "vehicle_id": vehicle.vehicle_id,
                "registration": vehicle.registration_number,
                "type": vehicle.vehicle_type,
                "km_since_service": round(km_since_service, 2),
                "km_until_service": round(max(0.0, km_remaining), 2),
                "current_status": vehicle.current_status,
                "urgency": "immediate" if km_since_service >= VEHICLE_LOCK_KM else "upcoming",
            })

    # Sort by km_since_service descending — most overdue first
    schedule.sort(key=lambda x: x["km_since_service"], reverse=True)
    return schedule