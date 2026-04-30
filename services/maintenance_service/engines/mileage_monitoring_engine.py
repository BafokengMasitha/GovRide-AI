"""
maintenance_service/engines/mileage_monitoring_engine.py
----------------------------------------------------------
Responsible for:
  1. Receiving completed trip mileage from Fleet Management
  2. Validating the mileage data
  3. Passing it to the Maintenance Rule Engine
  4. Triggering task creation if maintenance is due

Design reference:
  "INPUT AND VALIDATION:
   Fleet Management Service -> Sends completed trip mileage
   -> Mileage Monitoring Engine -> Is mileage valid?
      No  -> Invalid Mileage Data
      Yes -> Maintenance Rule Engine"

  "RULE APPLICATION:
   Maintenance Rule Engine -> Is maintenance due or overdue?
      No  -> Maintenance Not Required
      Yes -> Maintenance Task Manager"

Called automatically after every trip completes (odometer updated).
Also called manually via fleet health check.
"""

import logging
from typing import Optional

from maintenance_service.engines.maintenance_task_manager import (
    create_vehicle_maintenance_task,
    create_driver_hours_task,
)
from maintenance_service.models import TaskType

logger = logging.getLogger(__name__)

# Service interval constants (mirrors maintenance_wellbeing_engine.py)
SERVICE_INTERVAL_KM  = 10_000.0
WARNING_KM           = SERVICE_INTERVAL_KM * 0.80   # 8,000km
LOCK_KM              = SERVICE_INTERVAL_KM * 1.00   # 10,000km
DRIVER_WARNING_HOURS = 50.0
DRIVER_LOCK_HOURS    = 60.0


# ===========================================================================
# VALIDATION
# ===========================================================================

def _validate_mileage(odometer_km: float, last_service_km: float) -> list[str]:
    """
    Validates odometer and service readings.
    Design reference: "Is mileage valid? No -> Invalid Mileage Data"
    """
    errors = []
    if odometer_km < 0:
        errors.append(f"Invalid odometer reading: {odometer_km} km (cannot be negative).")
    if last_service_km < 0:
        errors.append(f"Invalid last service reading: {last_service_km} km.")
    if odometer_km < last_service_km:
        errors.append(
            f"Odometer ({odometer_km} km) is less than last service reading "
            f"({last_service_km} km). Check vehicle records."
        )
    return errors


# ===========================================================================
# MAINTENANCE RULE ENGINE
# ===========================================================================

def _apply_maintenance_rules(
    vehicle_id:       str,
    vehicle_reg:      str,
    odometer_km:      float,
    last_service_km:  float,
) -> dict:
    """
    Applies maintenance rules to determine if action is needed.

    Design reference:
      "Maintenance Rule Engine -> Is maintenance due or overdue?"

    Rules:
      km_since_service >= LOCK_KM (10,000km)  -> LOCKED, task created
      km_since_service >= WARNING_KM (8,000km) -> WARNING, task created
      otherwise                                -> OK, no action
    """
    km_since_service = odometer_km - last_service_km

    if km_since_service >= LOCK_KM:
        task = create_vehicle_maintenance_task(
            vehicle_id       = vehicle_id,
            vehicle_reg      = vehicle_reg,
            task_type        = TaskType.SCHEDULED_SERVICE,
            km_at_trigger    = odometer_km,
            km_since_service = km_since_service,
            message          = (
                f"Vehicle {vehicle_reg} has been automatically locked for maintenance. "
                f"{km_since_service:.0f} km since last service — "
                f"service interval of {SERVICE_INTERVAL_KM:.0f} km exceeded. "
                "Vehicle cannot be allocated until serviced."
            ),
        )
        return {
            "action":         "locked",
            "km_since_service": round(km_since_service, 1),
            "task_created":   task is not None,
            "task_id":        task.task_id if task else None,
        }

    if km_since_service >= WARNING_KM:
        km_remaining = LOCK_KM - km_since_service
        task = create_vehicle_maintenance_task(
            vehicle_id       = vehicle_id,
            vehicle_reg      = vehicle_reg,
            task_type        = TaskType.SCHEDULED_SERVICE,
            km_at_trigger    = odometer_km,
            km_since_service = km_since_service,
            message          = (
                f"Vehicle {vehicle_reg} is approaching its service interval. "
                f"{km_since_service:.0f} km since last service — "
                f"{km_remaining:.0f} km remaining before auto-lock. "
                "Schedule a service soon."
            ),
        )
        return {
            "action":         "warning",
            "km_since_service": round(km_since_service, 1),
            "km_remaining":   round(km_remaining, 1),
            "task_created":   task is not None,
            "task_id":        task.task_id if task else None,
        }

    return {
        "action":           "ok",
        "km_since_service": round(km_since_service, 1),
        "task_created":     False,
        "task_id":          None,
    }


# ===========================================================================
# MAIN FUNCTION — called after every trip
# ===========================================================================

def check_vehicle_after_trip(vehicle_id: str) -> dict:
    """
    Called automatically after a trip completes and odometer is updated.

    Design reference:
      "Fleet Management Service -> Sends completed trip mileage
       -> Mileage Monitoring Engine"

    Validates mileage data, applies maintenance rules,
    and creates a task if needed.
    """
    try:
        from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL

        vehicle = next((v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id), None)
        if not vehicle:
            return {"success": False, "errors": [f"Vehicle '{vehicle_id}' not found."]}

        # Step 1 — Validate mileage
        errors = _validate_mileage(vehicle.odometer_km, vehicle.last_service_odometer_km)
        if errors:
            logger.warning(f"[MileageMonitor] Invalid mileage for {vehicle_id}: {errors}")
            return {"success": False, "errors": errors}

        # Step 2 — Apply maintenance rules
        result = _apply_maintenance_rules(
            vehicle_id      = vehicle_id,
            vehicle_reg     = vehicle.registration_number,
            odometer_km     = vehicle.odometer_km,
            last_service_km = vehicle.last_service_odometer_km,
        )

        # Step 3 — Lock vehicle if needed and notify Fleet Manager
        if result["action"] == "locked":
            from fleet_management.models import VehicleStatus
            from fleet_management.engines.driver_vehicle_state_manager import compute_vehicle_readiness

            vehicle.current_status = VehicleStatus.MAINTENANCE
            vehicle.readiness_score = compute_vehicle_readiness(vehicle)

            # Notify Fleet Manager
            _notify_fleet_manager_locked(vehicle.registration_number, result)

        elif result["action"] == "warning":
            _notify_fleet_manager_warning(vehicle.registration_number, result)

        logger.info(
            f"[MileageMonitor] Vehicle {vehicle_id} — "
            f"action={result['action']}, km_since_service={result['km_since_service']}"
        )

        return {"success": True, **result}

    except Exception as e:
        logger.error(f"[MileageMonitor] Error checking vehicle {vehicle_id}: {e}")
        return {"success": False, "errors": [str(e)]}


def check_driver_after_trip(driver_id: str) -> dict:
    """
    Called after a trip completes to check driver hours.
    Creates a task if driver has exceeded the biweekly limit.
    """
    try:
        from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL

        driver = next((d for d in DRIVER_POOL if d.driver_id == driver_id), None)
        if not driver:
            return {"success": False, "errors": [f"Driver '{driver_id}' not found."]}

        hours = driver.hours_driven_this_period

        if hours >= DRIVER_LOCK_HOURS:
            task = create_driver_hours_task(
                driver_id   = driver_id,
                driver_name = driver.name,
                hours       = hours,
            )
            if task:
                _notify_fleet_manager_driver_hours(driver.name, hours)

            return {"success": True, "action": "suspended", "hours": hours}

        return {"success": True, "action": "ok", "hours": hours}

    except Exception as e:
        logger.error(f"[MileageMonitor] Error checking driver {driver_id}: {e}")
        return {"success": False, "errors": [str(e)]}


def run_full_mileage_check() -> dict:
    """
    Runs mileage and driver checks across the entire fleet.
    Called manually from Fleet Manager dashboard (Run Check button).
    """
    try:
        from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL, DRIVER_POOL

        vehicle_results = []
        for vehicle in VEHICLE_POOL:
            r = check_vehicle_after_trip(vehicle.vehicle_id)
            vehicle_results.append({
                "vehicle_id":  vehicle.vehicle_id,
                "registration": vehicle.registration_number,
                **r,
            })

        driver_results = []
        for driver in DRIVER_POOL:
            r = check_driver_after_trip(driver.driver_id)
            driver_results.append({
                "driver_id": driver.driver_id,
                "name":      driver.name,
                **r,
            })

        locked   = [v for v in vehicle_results if v.get("action") == "locked"]
        warnings = [v for v in vehicle_results if v.get("action") == "warning"]

        return {
            "success":         True,
            "vehicles_locked": len(locked),
            "vehicles_warning": len(warnings),
            "vehicles":        vehicle_results,
            "drivers":         driver_results,
        }

    except Exception as e:
        return {"success": False, "errors": [str(e)]}


# ===========================================================================
# NOTIFICATIONS
# ===========================================================================

def _notify_fleet_manager_locked(vehicle_reg: str, result: dict) -> None:
    """Notifies fleet managers when a vehicle is auto-locked for maintenance."""
    try:
        from fleet_management.engines.heuristic_allocation_engine import FLEET_MANAGERS
        from fleet_management.engines.notification_helper import notify

        for fm in FLEET_MANAGERS:
            notify(
                recipient_id = fm.user_id,
                message_type = "vehicle_locked",
                message      = (
                    f"Vehicle {vehicle_reg} has been automatically locked for maintenance. "
                    f"{result['km_since_service']:.0f} km since last service — "
                    f"10,000 km service interval exceeded. "
                    f"Task {result['task_id']} created. "
                    "Complete the service to restore availability."
                ),
            )
    except Exception as e:
        logger.error(f"[MileageMonitor] Failed to notify fleet manager (locked): {e}")


def _notify_fleet_manager_warning(vehicle_reg: str, result: dict) -> None:
    """Notifies fleet managers when a vehicle is approaching service interval."""
    try:
        from fleet_management.engines.heuristic_allocation_engine import FLEET_MANAGERS
        from fleet_management.engines.notification_helper import notify

        for fm in FLEET_MANAGERS:
            notify(
                recipient_id = fm.user_id,
                message_type = "maintenance_due",
                message      = (
                    f"Vehicle {vehicle_reg} is approaching its service interval. "
                    f"{result['km_since_service']:.0f} km since last service — "
                    f"{result['km_remaining']:.0f} km remaining before auto-lock. "
                    "Schedule a service soon."
                ),
            )
    except Exception as e:
        logger.error(f"[MileageMonitor] Failed to notify fleet manager (warning): {e}")


def _notify_fleet_manager_driver_hours(driver_name: str, hours: float) -> None:
    """Notifies fleet managers when a driver exceeds hours limit."""
    try:
        from fleet_management.engines.heuristic_allocation_engine import FLEET_MANAGERS
        from fleet_management.engines.notification_helper import notify

        for fm in FLEET_MANAGERS:
            notify(
                recipient_id = fm.user_id,
                message_type = "driver_hours_warning",
                message      = (
                    f"Driver {driver_name} has been suspended. "
                    f"{hours:.1f} hours driven this biweekly period — "
                    f"EU limit of 60 hours exceeded."
                ),
            )
    except Exception as e:
        logger.error(f"[MileageMonitor] Failed to notify fleet manager (driver): {e}")