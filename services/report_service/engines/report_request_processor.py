"""
report_service/engines/report_request_processor.py
-----------------------------------------------------
Responsible for:
  1. Validating that a trip exists and is in a reportable status
  2. Fetching all associated data from Fleet Management, Billing, and GIS
  3. Assembling a unified data object for the Report Compiler

Design reference:
  "Report Request Processor:
   - Validates that the trip exists and has reached COMPLETED or ARRIVING status
   - Returns an Invalid Trip Response if validation fails
   - Passes the validated trip ID to the Data Fetcher"

  "Data Fetcher:
   - Retrieves trip details and lifecycle timestamps from Fleet Management
   - Retrieves billing record and cost breakdown from the Billing Service
   - Retrieves terrain analysis from the GIS Service
   - Assembles a unified data object and passes it to the Report Compiler"
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Trips must be in one of these statuses to generate a report
REPORTABLE_STATUSES = {"arriving", "completed"}


# ===========================================================================
# VALIDATION
# ===========================================================================

def validate_trip_for_report(trip_id: str) -> dict:
    """
    Validates that the trip exists and is in a reportable status.

    Design reference:
      "Validates that the trip exists and has reached COMPLETED or ARRIVING status"
      "Returns an Invalid Trip Response if validation fails"
    """
    try:
        from fleet_management.engines.trip_request_processor import get_trip
        trip = get_trip(trip_id)

        if not trip:
            return {"valid": False, "errors": [f"Trip '{trip_id}' not found."]}

        if trip.status.value not in REPORTABLE_STATUSES:
            return {
                "valid": False,
                "errors": [
                    f"Trip '{trip_id}' is not in a reportable status. "
                    f"Current status: {trip.status.value}. "
                    f"Reports can only be generated for ARRIVING or COMPLETED trips."
                ]
            }

        return {"valid": True, "trip": trip, "errors": []}

    except Exception as e:
        logger.error(f"[ReportProcessor] Validation error for {trip_id}: {e}")
        return {"valid": False, "errors": [str(e)]}


# ===========================================================================
# DATA FETCHER
# ===========================================================================

def fetch_report_data(trip_id: str) -> dict:
    """
    Fetches all data needed to compile the report.

    Design reference:
      "Retrieves trip details and lifecycle timestamps from Fleet Management"
      "Retrieves billing record and cost breakdown from the Billing Service"
      "Retrieves terrain analysis from the GIS Service"
      "Assembles a unified data object and passes it to the Report Compiler"
    """
    # Step 1 — Validate
    validation = validate_trip_for_report(trip_id)
    if not validation["valid"]:
        return {"success": False, "errors": validation["errors"]}

    trip = validation["trip"]

    # Step 2 — Fetch fleet management data
    fleet_data = _fetch_fleet_data(trip)

    # Step 3 — Fetch billing data
    billing_data = _fetch_billing_data(trip_id)

    # Step 4 — Fetch GIS terrain data
    terrain_data = _fetch_terrain_data(trip)

    # Step 5 — Assemble unified data object
    report_data = {
        "trip":    fleet_data,
        "billing": billing_data,
        "terrain": terrain_data,
    }

    logger.info(
        f"[ReportProcessor] Data fetched for {trip_id} — "
        f"billing={'found' if billing_data else 'not found'} | "
        f"terrain={'found' if terrain_data else 'not found'}"
    )

    return {"success": True, "data": report_data, "errors": []}


def _fetch_fleet_data(trip) -> dict:
    """Fetches vehicle, driver, and employee details for the trip."""
    try:
        from fleet_management.engines.heuristic_allocation_engine import (
            VEHICLE_POOL, DRIVER_POOL, EMPLOYEES, ADMIN_MANAGERS
        )

        vehicle = next(
            (v for v in VEHICLE_POOL if v.vehicle_id == trip.assigned_vehicle_id), None
        )
        driver = next(
            (d for d in DRIVER_POOL if d.driver_id == trip.assigned_driver_id), None
        )
        employee = next(
            (e for e in EMPLOYEES if e.user_id == trip.user_id), None
        )
        admin = next(
            (a for a in ADMIN_MANAGERS
             if employee and a.ministry_id == employee.ministry_id), None
        )

        # Ministry name map
        ministry_names = {
            "M001": "Ministry of Health",
            "M002": "Ministry of Education",
            "M003": "Ministry of Finance",
            "M004": "Ministry of Tourism",
        }

        return {
            "trip_id":            trip.request_id,
            "status":             trip.status.value,
            "trip_date":          trip.trip_date,
            "pickup_location":    trip.pickup_location,
            "pickup_district":    trip.pickup_district or "—",
            "destination":        trip.destination,
            "destination_district": trip.destination_district or "—",
            "purpose":            trip.purpose,
            "passengers":         trip.passengers,
            "routine_trip_id":    trip.routine_trip_id,
            # Employee
            "employee_id":        trip.user_id,
            "employee_name":      employee.name if employee else trip.user_id,
            "ministry_id":        employee.ministry_id if employee else "—",
            "ministry_name":      ministry_names.get(
                                      employee.ministry_id if employee else "", "—"
                                  ),
            # Vehicle
            "vehicle_id":         trip.assigned_vehicle_id or "—",
            "vehicle_reg":        vehicle.registration_number if vehicle else "—",
            "vehicle_type":       vehicle.vehicle_type.value if vehicle else "—",
            "vehicle_fuel":       vehicle.fuel_type.value if vehicle else "—",
            # Driver
            "driver_id":          trip.assigned_driver_id or "—",
            "driver_name":        driver.name if driver else "—",
            "driver_licence":     driver.license_number if driver else "—",
            # Odometer
            "start_km":           trip.start_km,
            "end_km":             trip.end_km,
            # Lifecycle timestamps
            "created_at":         trip.created_at,
            "approved_by":        trip.approved_by or "—",
            "approved_at":        trip.approved_at,
            "allocated_at":       trip.allocated_at,
            "started_at":         trip.started_at,
            "arrived_at":         trip.arrived_at,
            "completed_at":       trip.completed_at,
            # Priority
            "priority_score":     trip.priority_score,
            # Terrain metadata from trip
            "terrain_difficulty_score": trip.terrain_difficulty_score,
            "vehicle_hint":       trip.vehicle_hint,
        }

    except Exception as e:
        logger.error(f"[ReportProcessor] Fleet data error: {e}")
        return {"trip_id": trip.request_id, "error": str(e)}


def _fetch_billing_data(trip_id: str) -> Optional[dict]:
    """Fetches billing record for the trip."""
    try:
        from billing_service.engines.billing_record_manager import get_records_by_trip
        records = get_records_by_trip(trip_id)
        if not records:
            return None
        r = records[-1]  # Most recent billing record
        return {
            "billing_id":        r.billing_id,
            "distance_km":       r.distance_km,
            "distance_method":   r.distance_method.value,
            "rate_per_km":       r.rate_per_km,
            "trip_cost_lsl":     r.trip_cost_lsl,
            "provider_payout_lsl": r.provider_payout_lsl,
            "category":          r.category.value,
            "district_route":    r.district_route or "—",
            "fiscal_year":       r.fiscal_year,
            "billed_at":         r.billed_at,
        }
    except Exception as e:
        logger.warning(f"[ReportProcessor] Billing data error for {trip_id}: {e}")
        return None


def _fetch_terrain_data(trip) -> Optional[dict]:
    """Fetches terrain analysis for the trip destination."""
    try:
        if trip.terrain_difficulty_score is None:
            return None
        return {
            "tds_score":      trip.terrain_difficulty_score,
            "vehicle_hint":   trip.vehicle_hint or "—",
            "destination":    trip.destination,
            "district":       trip.destination_district or "—",
        }
    except Exception as e:
        logger.warning(f"[ReportProcessor] Terrain data error: {e}")
        return None