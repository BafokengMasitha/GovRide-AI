"""
fleet_management/engines/driver_vehicle_state_manager.py
---------------------------------------------------------
Responsible for:
  1. Computing vehicle readiness scores based on mileage, age and service recency
  2. Updating odometer readings as trips complete
  3. Tracking and accumulating driver hours across trips
  4. Resetting driver hours on a biweekly cycle
  5. Providing current availability snapshots for the allocation engine

Design reference:
  - "Tracks availability & readiness of drivers and vehicles"
  - Called by the trip lifecycle engine when trips complete (odometer + hours update)
  - Called by the allocation engine before selecting vehicles (readiness refresh)

Readiness Score Formula (research-based):
  Based on Jardine et al. (Maintenance, Replacement and Reliability, 2006)
  and Pintelon & Parodi-Herz (2008) fleet reliability models.

  readiness = (mileage_factor x 0.5) + (age_factor x 0.2) + (service_factor x 0.3)

  mileage_factor  -- how far the vehicle is from its next service (0.0-1.0)
                     uses last_service_odometer_km for accurate km-since-service
  age_factor      -- degradation based on years since manufacture_date (0.0-1.0)
  service_factor  -- time elapsed since last_service_date in days (0.0-1.0)

  Weights reflect that mileage is the strongest predictor of mechanical
  failure in operational mixed-terrain fleets (urban + rural, as in Lesotho).

Driver Hours Policy:
  Based on EU Drivers Hours Regulation (EC) No 561/2006.
  Maximum 60 hours per 14-day (biweekly) period.
  Hours accumulate in hours_driven_this_period on the Driver model.
  Reset is driven by hours_period_start on the Driver model.
  Reset automatically every 14 days — no manual intervention needed.

Service Interval:
  10,000 km -- standard for mixed urban/rural government fleets in Southern Africa.
  Aligns with South African National Roads Agency and regional fleet policies.
"""

from datetime import datetime
from fleet_management.models import (
    Vehicle,
    VehicleStatus,
    Driver,
    DriverStatus,
)
from fleet_management.engines.heuristic_allocation_engine import (
    get_vehicle_pool as _get_vp,
    get_driver_pool as _get_dp,
)


# ===========================================================================
# CONSTANTS
# ===========================================================================

SERVICE_INTERVAL_KM       = 10_000   # km between scheduled services
MAX_VEHICLE_AGE_YEARS     = 15       # vehicles older than this score 0.0 on age factor
MAX_SERVICE_GAP_DAYS      = 365      # vehicles unserviced longer than this score 0.0
MAX_DRIVER_HOURS_BIWEEKLY = 60.0     # EU standard -- max hours per 14-day period
DRIVER_HOURS_RESET_DAYS   = 14       # biweekly reset cycle


# ===========================================================================
# VEHICLE READINESS SCORING
# ===========================================================================

def _compute_mileage_factor(vehicle: Vehicle) -> float:
    """
    How close the vehicle is to its next service threshold.

    Formula:
      km_since_service = odometer_km - last_service_odometer_km
      mileage_factor = 1.0 - (km_since_service / SERVICE_INTERVAL_KM)

    A vehicle at 0km since last service scores 1.0.
    A vehicle at exactly the service limit scores 0.0.
    A vehicle past the service limit is clamped to 0.0.

    Design note:
      Uses last_service_odometer_km from the Vehicle model for an accurate
      km-since-service reading rather than modulo approximation.
    """
    km_since_service = vehicle.odometer_km - vehicle.last_service_odometer_km

    # Guard against bad data (e.g. last_service_odometer > current odometer)
    if km_since_service < 0:
        km_since_service = 0.0

    factor = 1.0 - (km_since_service / SERVICE_INTERVAL_KM)
    return max(0.0, min(1.0, factor))


def _compute_age_factor(vehicle: Vehicle) -> float:
    """
    Degradation based on years since the vehicle's manufacture date.

    Formula:
      age_years = (now - manufacture_date).days / 365.25
      age_factor = 1.0 - (age_years / MAX_VEHICLE_AGE_YEARS)

    A brand new vehicle scores 1.0.
    A vehicle at MAX_VEHICLE_AGE_YEARS scores 0.0.

    Design note:
      Uses manufacture_date from the Vehicle model for an accurate age
      calculation. If manufacture_date is not recorded, a neutral score
      of 0.5 is returned rather than penalising the vehicle unfairly.
    """
    if vehicle.manufacture_date is None:
        return 0.5  # Unknown manufacture date -- neutral score

    years_in_service = (datetime.now() - vehicle.manufacture_date).days / 365.25
    factor = 1.0 - (years_in_service / MAX_VEHICLE_AGE_YEARS)
    return max(0.0, min(1.0, factor))


def _compute_service_factor(vehicle: Vehicle) -> float:
    """
    Time elapsed since last service in days.

    Formula:
      days_since_service = (now - last_service_date).days
      service_factor = 1.0 - (days_since_service / MAX_SERVICE_GAP_DAYS)

    A vehicle serviced today scores 1.0.
    A vehicle unserviced for MAX_SERVICE_GAP_DAYS scores 0.0.

    Design note:
      Even vehicles with low mileage degrade over time due to fluid
      degradation, rubber perishing, and corrosion. This factor captures
      calendar-based degradation independent of usage.
      Reference: Pintelon & Parodi-Herz (2008).
    """
    if vehicle.last_service_date is None:
        return 0.0  # No service record -- worst case

    days_since_service = (datetime.now() - vehicle.last_service_date).days
    factor = 1.0 - (days_since_service / MAX_SERVICE_GAP_DAYS)
    return max(0.0, min(1.0, factor))


def compute_vehicle_readiness(vehicle: Vehicle) -> float:
    """
    Computes the composite readiness score for a vehicle.

    Formula (Jardine et al., 2006):
      readiness = (mileage_factor x 0.5) + (age_factor x 0.2) + (service_factor x 0.3)

    Weights:
      0.5 -- mileage is the strongest predictor of mechanical failure
      0.2 -- age contributes to latent degradation
      0.3 -- service recency ensures time-based maintenance is captured

    Score range: 0.0 (not ready) to 1.0 (fully ready)
    """
    mileage_factor = _compute_mileage_factor(vehicle)
    age_factor     = _compute_age_factor(vehicle)
    service_factor = _compute_service_factor(vehicle)

    score = (mileage_factor * 0.5) + (age_factor * 0.2) + (service_factor * 0.3)
    return round(max(0.0, min(1.0, score)), 4)


def refresh_all_vehicle_readiness() -> list[dict]:
    """
    Recomputes and updates readiness_score for all vehicles in the pool.
    Called periodically (e.g. at the start of each day) or before allocation
    to ensure the allocation engine always has current readiness data.

    Returns a summary of all vehicles and their updated scores.
    """
    results = []
    for vehicle in _get_vp():
        old_score = vehicle.readiness_score
        new_score = compute_vehicle_readiness(vehicle)
        vehicle.readiness_score = new_score
        results.append({
            "vehicle_id": vehicle.vehicle_id,
            "registration": vehicle.registration_number,
            "old_score": old_score,
            "new_score": new_score,
            "status": vehicle.current_status,
        })
    return results


# ===========================================================================
# ODOMETER UPDATES
# ===========================================================================

def update_vehicle_odometer(vehicle_id: str, km_travelled: float) -> dict:
    """
    Updates the odometer reading of a vehicle after a trip completes.
    Called by the trip lifecycle engine on trip completion.

    After updating the odometer, readiness_score is recomputed immediately
    so the allocation engine always has fresh data for the next allocation.

    Design note:
      km_travelled is calculated from the GPS track recorded during the trip.
      The GIS service will eventually compute this more accurately from the
      route geometry. For now it is passed in directly.
    """
    vehicle = next((v for v in _get_vp() if v.vehicle_id == vehicle_id), None)
    if not vehicle:
        return {
            "success": False,
            "errors": [f"Vehicle '{vehicle_id}' not found."]
        }

    if km_travelled < 0:
        return {
            "success": False,
            "errors": ["km_travelled cannot be negative."]
        }

    vehicle.odometer_km += km_travelled

    # Recompute readiness immediately after odometer update
    vehicle.readiness_score = compute_vehicle_readiness(vehicle)
    try:
        from database.db_loaders import sync_vehicle_odometer
        sync_vehicle_odometer(vehicle.vehicle_id, vehicle.odometer_km, vehicle.readiness_score)
    except Exception as _exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[StateManager] sync_vehicle_odometer failed: {_exc}")

    return {
        "success": True,
        "vehicle_id": vehicle_id,
        "new_odometer_km": vehicle.odometer_km,
        "km_since_last_service": vehicle.odometer_km - vehicle.last_service_odometer_km,
        "new_readiness_score": vehicle.readiness_score,
    }


def record_vehicle_service(vehicle_id: str) -> dict:
    """
    Records that a vehicle has been serviced.
    Updates last_service_date and last_service_odometer_km.
    Recomputes readiness immediately — score should jump significantly.

    Called by the Maintenance & Wellbeing Engine or Fleet Manager
    after a vehicle returns from the workshop.
    """
    vehicle = next((v for v in _get_vp() if v.vehicle_id == vehicle_id), None)
    if not vehicle:
        return {
            "success": False,
            "errors": [f"Vehicle '{vehicle_id}' not found."]
        }

    vehicle.last_service_date = datetime.now()
    vehicle.last_service_odometer_km = vehicle.odometer_km

    # Recompute readiness -- mileage and service factors should now be high
    vehicle.readiness_score = compute_vehicle_readiness(vehicle)
    try:
        from database.db_loaders import sync_vehicle_service
        sync_vehicle_service(vehicle.vehicle_id, vehicle.last_service_date,
                             vehicle.last_service_odometer_km, vehicle.readiness_score)
    except Exception as _exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[StateManager] sync_vehicle_service failed: {_exc}")

    return {
        "success": True,
        "vehicle_id": vehicle_id,
        "serviced_at_odometer_km": vehicle.odometer_km,
        "new_readiness_score": vehicle.readiness_score,
        "message": "Vehicle service recorded. Readiness score updated.",
    }


# ===========================================================================
# DRIVER HOURS TRACKING
# ===========================================================================

def _check_and_reset_driver_hours(driver: Driver) -> bool:
    """
    Resets hours_driven_this_period if the 14-day biweekly period has elapsed.
    Uses hours_period_start on the Driver model -- no module-level state needed.

    Returns True if a reset was performed, False otherwise.
    """
    days_since_reset = (datetime.now() - driver.hours_period_start).days
    if days_since_reset >= DRIVER_HOURS_RESET_DAYS:
        driver.hours_driven_this_period = 0.0
        driver.hours_period_start = datetime.now()
        return True
    return False


def update_driver_hours(driver_id: str, hours_driven: float) -> dict:
    """
    Adds hours to a driver's biweekly accumulator after a trip completes.
    Called by the trip lifecycle engine on trip completion.

    Design reference:
      EU Drivers Hours Regulation (EC) No 561/2006 --
      maximum 60 hours per 14-day period.

    If the biweekly reset is due, hours are reset before adding the new ones.
    This ensures the window always reflects the current 14-day period.

    If the driver hits the 60-hour limit, status is set to SUSPENDED.
    The Maintenance & Wellbeing Engine enforces this further.
    """
    driver = next((d for d in _get_dp() if d.driver_id == driver_id), None)
    if not driver:
        return {
            "success": False,
            "errors": [f"Driver '{driver_id}' not found."]
        }

    if hours_driven < 0:
        return {
            "success": False,
            "errors": ["hours_driven cannot be negative."]
        }

    # Check and apply biweekly reset before adding new hours
    was_reset = _check_and_reset_driver_hours(driver)

    driver.hours_driven_this_period += hours_driven
    try:
        from database.db_loaders import sync_driver_hours
        sync_driver_hours(driver.driver_id, driver.hours_driven_this_period, driver.hours_period_start)
    except Exception as _exc:
        import logging
        logging.getLogger("govride.fleet").warning(f"[StateManager] sync_driver_hours failed: {_exc}")

    hours_remaining = MAX_DRIVER_HOURS_BIWEEKLY - driver.hours_driven_this_period
    at_limit = driver.hours_driven_this_period >= MAX_DRIVER_HOURS_BIWEEKLY

    if at_limit:
        driver.status = DriverStatus.SUSPENDED
        try:
            from database.db_loaders import sync_driver_status
            sync_driver_status(driver.driver_id, DriverStatus.SUSPENDED)
        except Exception as _exc:
            import logging
            logging.getLogger("govride.fleet").warning(f"[StateManager] sync driver SUSPENDED failed: {_exc}")

    return {
        "success": True,
        "driver_id": driver_id,
        "hours_driven_this_period": driver.hours_driven_this_period,
        "hours_remaining": max(0.0, hours_remaining),
        "period_start": driver.hours_period_start,
        "period_reset_applied": was_reset,
        "at_limit": at_limit,
        "status": driver.status,
    }


def reset_driver_hours_manually(driver_id: str) -> dict:
    """
    Manually resets a driver's hour accumulator.
    Used by the Fleet Manager for exceptional circumstances
    (e.g. correcting a data entry error).

    Also reinstates a SUSPENDED driver to AVAILABLE.
    """
    driver = next((d for d in _get_dp() if d.driver_id == driver_id), None)
    if not driver:
        return {
            "success": False,
            "errors": [f"Driver '{driver_id}' not found."]
        }

    driver.hours_driven_this_period = 0.0
    driver.hours_period_start = datetime.now()

    if driver.status == DriverStatus.SUSPENDED:
        driver.status = DriverStatus.AVAILABLE

    return {
        "success": True,
        "driver_id": driver_id,
        "message": "Driver hours reset. Driver reinstated to AVAILABLE.",
    }


# ===========================================================================
# AVAILABILITY SNAPSHOT
# ===========================================================================

def get_fleet_availability_snapshot() -> dict:
    """
    Returns a current snapshot of all vehicle and driver availability.
    Used by the Fleet Manager dashboard and the allocation engine.

    Design reference:
      "Tracks availability & readiness of drivers and vehicles"
    """
    vehicles_available = [
        {
            "vehicle_id": v.vehicle_id,
            "registration": v.registration_number,
            "type": v.vehicle_type,
            "readiness_score": v.readiness_score,
            "odometer_km": v.odometer_km,
            "km_since_last_service": v.odometer_km - v.last_service_odometer_km,
            "status": v.current_status,
        }
        for v in _get_vp()
        if v.current_status == VehicleStatus.AVAILABLE
    ]

    drivers_available = [
        {
            "driver_id": d.driver_id,
            "name": d.name,
            "hours_driven_this_period": d.hours_driven_this_period,
            "hours_remaining": max(0.0, MAX_DRIVER_HOURS_BIWEEKLY - d.hours_driven_this_period),
            "period_start": d.hours_period_start,
            "status": d.status,
        }
        for d in _get_dp()
        if d.status == DriverStatus.AVAILABLE
    ]

    return {
        "success": True,
        "vehicles_available": len(vehicles_available),
        "drivers_available": len(drivers_available),
        "vehicles": vehicles_available,
        "drivers": drivers_available,
    }