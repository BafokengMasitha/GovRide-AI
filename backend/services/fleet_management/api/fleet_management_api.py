"""
fleet_management/api/fleet_management_api.py
---------------------------------------------
FastAPI router for the Fleet Management Service.

All endpoints are organised by actor:
  - Employee    : submit trips, request tokens, confirm completion
  - Admin Manager: approve/reject trips, request elevation
  - Driver      : authenticate, update GPS, mark arrived
  - Fleet Manager: override allocation, view fleet, handle disruptions
  - Director    : approve elevations when admin quota exhausted

Design principles:
  - Every engine function returns a dict with 'success' and 'errors'
  - API layer translates those into proper HTTP status codes
  - 200 for success, 400 for bad input, 404 for not found, 409 for
    state conflicts (e.g. trip not in correct status)
  - Request/response models are defined inline using Pydantic
  - No business logic in this file — only routing and HTTP translation
"""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from datetime import datetime
from typing import Optional

from fleet_management.models import (
    TripRequestIn,
    AdminApprovalIn,
    AllocationIn,
    TokenRequestIn,
    TokenMode,
    TripAuthIn,
)
from fleet_management.engines.trip_request_processor import (
    create_trip_request,
    get_trip,
    get_trips_by_user,
    get_trips_by_status,
    TRIP_REQUESTS,
)
from fleet_management.engines.heuristic_allocation_engine import (
    process_admin_decision,
    fleet_manager_override,
)
from fleet_management.engines.token_generator_engine import (
    get_token_for_employee,
    consume_token,
)
from fleet_management.engines.trip_lifecycle_engine import (
    start_trip,
    update_gps,
    driver_mark_arrived,
    employee_confirm_completion,
    get_trip_status,
)
from fleet_management.engines.driver_vehicle_state_manager import (
    get_fleet_availability_snapshot,
    update_vehicle_odometer,
    record_vehicle_service,
    update_driver_hours,
    reset_driver_hours_manually,
)
from fleet_management.engines.maintenance_wellbeing_engine import (
    run_full_fleet_health_check,
    get_maintenance_schedule,
    run_vehicle_maintenance_check,
)
from fleet_management.engines.dynamic_reallocation_engine import (
    handle_disruption,
    DisruptionType,
)
from fleet_management.engines.priority_policy_engine import (
    compute_priority_score,
    approve_director_elevation,
    get_admin_elevation_status,
)
from fleet_management.engines.standby_market_engine import (
    get_provider_rankings,
)
from fleet_management.engines.vehicle_suitability_module import (
    apply_suitability_to_trip,
    get_suitability_for_score,
)
from fleet_management.engines.optimization_engine import batch_solve


router = APIRouter(prefix="/fleet", tags=["Fleet Management"])


# ===========================================================================
# HELPER
# ===========================================================================

def _raise(result: dict) -> None:
    """
    Translates engine error results into HTTP exceptions.
    Keeps endpoint handlers clean — just call _raise(result) if not success.
    """
    errors = result.get("errors", ["An unknown error occurred."])
    first_error = errors[0] if errors else "An unknown error occurred."

    if "not found" in first_error.lower():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=first_error)
    if "not pending" in first_error.lower() or \
       "cannot be" in first_error.lower() or \
       "not allocated" in first_error.lower() or \
       "not ongoing" in first_error.lower() or \
       "not ready" in first_error.lower() or \
       "not active" in first_error.lower():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=first_error)

    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=first_error)


# ===========================================================================
# REQUEST MODELS (API-layer only)
# ===========================================================================

class GPSUpdateIn(BaseModel):
    latitude: float
    longitude: float


class DriverArrivalIn(BaseModel):
    driver_id: str


class DisruptionIn(BaseModel):
    disruption_type: DisruptionType


class ElevationRequestIn(BaseModel):
    admin_id: str
    elevation_requested: bool = False


class DirectorApprovalIn(BaseModel):
    director_id: str
    admin_id: str


class OdometerUpdateIn(BaseModel):
    vehicle_id: str
    km_travelled: float


class DriverHoursUpdateIn(BaseModel):
    driver_id: str
    hours_driven: float


class ServiceRecordIn(BaseModel):
    vehicle_id: str


class DriverHoursResetIn(BaseModel):
    driver_id: str


class ProviderRankingIn(BaseModel):
    pickup_latitude: float
    pickup_longitude: float


# ===========================================================================
# EMPLOYEE ENDPOINTS
# ===========================================================================

@router.post(
    "/trips",
    status_code=status.HTTP_201_CREATED,
    summary="Submit a new trip request",
    description=(
        "Employee submits a trip request. Trip is created in PENDING status "
        "awaiting Admin Manager approval."
    ),
)
def submit_trip_request(data: TripRequestIn):
    result = create_trip_request(data)
    if not result["success"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result["errors"],
        )
    trip = result["trip"]
    return {
        "trip_id": trip.request_id,
        "status": trip.status,
        "message": "Trip request submitted successfully. Awaiting Admin Manager approval.",
    }


@router.get(
    "/trips/{trip_id}",
    summary="Get trip status and details",
    description="Returns the current status, assignment and tracking details for a trip.",
)
def get_trip_details(trip_id: str):
    result = get_trip_status(trip_id)
    if not result["success"]:
        _raise(result)
    return result


@router.get(
    "/trips/user/{user_id}",
    summary="Get all trips for an employee",
    description="Returns all trips submitted by a specific employee.",
)
def get_employee_trips(user_id: str):
    trips = get_trips_by_user(user_id)
    return {
        "user_id": user_id,
        "total": len(trips),
        "trips": [
            {
                "trip_id": t.request_id,
                "destination": t.destination,
                "trip_date": t.trip_date,
                "status": t.status,
                "priority_score": t.priority_score,
            }
            for t in trips
        ],
    }


@router.post(
    "/trips/{trip_id}/token",
    summary="Request trip authentication token",
    description=(
        "Employee requests their QR or text token after allocation. "
        "If the token has expired, a fresh one is automatically issued."
    ),
)
def request_trip_token(trip_id: str, data: TokenRequestIn):
    result = get_token_for_employee(data)
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/trips/{trip_id}/confirm",
    summary="Employee confirms trip completion",
    description=(
        "Employee confirms they have received the service at the destination. "
        "Moves trip from ARRIVING to COMPLETED and releases vehicle and driver."
    ),
)
def confirm_trip_completion(trip_id: str, user_id: str):
    result = employee_confirm_completion(trip_id, user_id)
    if not result["success"]:
        _raise(result)
    return result


# ===========================================================================
# ADMIN MANAGER ENDPOINTS
# ===========================================================================

@router.patch(
    "/trips/{trip_id}/approve",
    summary="Admin Manager approves or rejects a trip",
    description=(
        "The only mandatory human step. On approval, the system immediately "
        "computes the priority score and auto-allocates a vehicle and driver."
    ),
)
def approve_trip(trip_id: str, admin_id: str, data: AdminApprovalIn):
    result = process_admin_decision(trip_id, admin_id, data)
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/trips/{trip_id}/elevate",
    summary="Request priority elevation for a trip",
    description=(
        "Admin Manager requests elevation of a trip above its natural tier. "
        "Consumes one elevation token from the admin's biweekly quota (max 3). "
        "If quota exhausted, trip is flagged for Director digital signature."
    ),
)
def elevate_trip_priority(trip_id: str, data: ElevationRequestIn):
    result = compute_priority_score(
        trip_id,
        admin_id=data.admin_id,
        elevation_requested=data.elevation_requested,
    )
    if not result["success"]:
        _raise(result)
    return result


@router.get(
    "/admin/{admin_id}/elevation-status",
    summary="Get admin elevation token status",
    description=(
        "Returns how many elevation tokens an admin has used and how many "
        "remain in the current biweekly period."
    ),
)
def get_elevation_status(admin_id: str):
    return get_admin_elevation_status(admin_id)


# ===========================================================================
# DRIVER ENDPOINTS
# ===========================================================================

@router.post(
    "/trips/{trip_id}/start",
    summary="Driver authenticates to start trip",
    description=(
        "Driver scans or enters the token to authenticate and start the trip. "
        "Token is consumed — cannot be reused. Moves trip to ONGOING."
    ),
)
def start_trip_endpoint(trip_id: str, data: TripAuthIn):
    result = start_trip(trip_id, data.token_value)
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/trips/{trip_id}/gps",
    summary="Update live GPS coordinates",
    description=(
        "Driver's device sends GPS coordinates during an ONGOING trip. "
        "Each update is appended to the route history."
    ),
)
def update_trip_gps(trip_id: str, data: GPSUpdateIn):
    result = update_gps(trip_id, data.latitude, data.longitude)
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/trips/{trip_id}/arrived",
    summary="Driver marks arrival at destination",
    description=(
        "Driver marks that they have arrived. Moves trip from ONGOING to ARRIVING. "
        "Employee must then confirm completion to close the trip."
    ),
)
def mark_arrived(trip_id: str, data: DriverArrivalIn):
    result = driver_mark_arrived(trip_id, data.driver_id)
    if not result["success"]:
        _raise(result)
    return result


# ===========================================================================
# FLEET MANAGER ENDPOINTS
# ===========================================================================

@router.patch(
    "/trips/{trip_id}/override",
    summary="Fleet Manager overrides vehicle/driver allocation",
    description=(
        "Optional step. System has already auto-allocated. Fleet Manager can "
        "swap the vehicle, driver, or both. A fresh token is issued after override."
    ),
)
def override_allocation(trip_id: str, data: AllocationIn):
    result = fleet_manager_override(trip_id, data)
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/trips/{trip_id}/disrupt",
    summary="Report a disruption event",
    description=(
        "Reports a disruption on an active trip. "
        "System automatically handles reallocation based on disruption type. "
        "Types: vehicle_breakdown, driver_emergency, trip_cancellation, "
        "employee_no_show, route_blocked, vehicle_recalled."
    ),
)
def report_disruption(trip_id: str, data: DisruptionIn):
    result = handle_disruption(trip_id, data.disruption_type)
    if not result["success"]:
        _raise(result)
    return result


@router.get(
    "/fleet/snapshot",
    summary="Get fleet availability snapshot",
    description=(
        "Returns all currently available vehicles and drivers with "
        "readiness scores, odometer readings and hours remaining."
    ),
)
def fleet_snapshot():
    return get_fleet_availability_snapshot()


@router.get(
    "/fleet/maintenance",
    summary="Get vehicle maintenance schedule",
    description=(
        "Returns vehicles approaching or past their service threshold, "
        "sorted by urgency (most overdue first)."
    ),
)
def maintenance_schedule():
    return get_maintenance_schedule()


@router.post(
    "/fleet/health-check",
    summary="Run full fleet health check",
    description=(
        "Runs vehicle maintenance and driver wellbeing checks across the "
        "entire fleet. Locks overdue vehicles and suspends drivers at hour limit. "
        "Returns fleet_ready: true/false."
    ),
)
def fleet_health_check():
    return run_full_fleet_health_check()


@router.post(
    "/fleet/maintenance-check",
    summary="Run vehicle maintenance check",
    description="Checks all vehicles against the 10,000km service threshold.",
)
def vehicle_maintenance_check():
    return run_vehicle_maintenance_check()


@router.get(
    "/trips/{trip_id}/providers",
    summary="Get ranked standby provider list",
    description=(
        "Returns all available standby providers ranked by score for a trip. "
        "Used by Fleet Manager to inspect provider selection before escalation."
    ),
)
def get_ranked_providers(trip_id: str, data: ProviderRankingIn):
    result = get_provider_rankings(
        trip_id, data.pickup_latitude, data.pickup_longitude
    )
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/fleet/vehicles/odometer",
    summary="Update vehicle odometer after trip",
    description=(
        "Records km travelled and updates the vehicle odometer. "
        "Readiness score is recomputed immediately after update."
    ),
)
def update_odometer(data: OdometerUpdateIn):
    result = update_vehicle_odometer(data.vehicle_id, data.km_travelled)
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/fleet/vehicles/service",
    summary="Record a vehicle service",
    description=(
        "Records that a vehicle has been serviced. Updates last_service_date "
        "and last_service_odometer_km. Readiness score is recomputed immediately."
    ),
)
def record_service(data: ServiceRecordIn):
    result = record_vehicle_service(data.vehicle_id)
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/fleet/drivers/hours",
    summary="Update driver hours after trip",
    description=(
        "Adds hours to a driver's biweekly accumulator. "
        "Driver is automatically suspended if 60-hour limit is reached."
    ),
)
def update_hours(data: DriverHoursUpdateIn):
    result = update_driver_hours(data.driver_id, data.hours_driven)
    if not result["success"]:
        _raise(result)
    return result


@router.post(
    "/fleet/drivers/reset-hours",
    summary="Manually reset driver hours",
    description=(
        "Fleet Manager manually resets a driver's hour accumulator. "
        "Reinstates suspended drivers to AVAILABLE."
    ),
)
def reset_hours(data: DriverHoursResetIn):
    result = reset_driver_hours_manually(data.driver_id)
    if not result["success"]:
        _raise(result)
    return result


# ===========================================================================
# VEHICLE SUITABILITY ENDPOINTS
# ===========================================================================

class SuitabilityApplyIn(BaseModel):
    terrain_difficulty_score: float


@router.post(
    "/trips/{trip_id}/suitability",
    summary="Apply terrain suitability to a trip",
    description=(
        "Called by the GIS service after computing the Terrain Difficulty Score. "
        "Converts the score into a vehicle hint and suitability scores, "
        "then writes them onto the trip for use by the Allocation Engine."
    ),
)
def apply_terrain_suitability(trip_id: str, data: SuitabilityApplyIn):
    result = apply_suitability_to_trip(trip_id, data.terrain_difficulty_score)
    if not result["success"]:
        _raise(result)
    return result


@router.get(
    "/suitability/{score}",
    summary="Get vehicle suitability for a terrain score",
    description=(
        "Returns the vehicle hint and per-vehicle suitability scores "
        "for a given terrain difficulty score (0.0-1.0). "
        "Used by Fleet Manager dashboard for inspection."
    ),
)
def get_terrain_suitability(score: float):
    return get_suitability_for_score(score)


# ===========================================================================
# OPTIMIZATION ENDPOINTS
# ===========================================================================

class BatchSolveIn(BaseModel):
    trip_date: datetime
    vehicle_type_filter: Optional[str] = None


@router.post(
    "/optimize/batch",
    summary="Run batch optimization for a specific date",
    description=(
        "Triggered when many trips for the same day need optimisation. "
        "Runs the MILP solver (or heuristic fallback) across all pending trips "
        "for the given date. Returns updated assignments and auditable justification JSON."
    ),
)
def run_batch_optimization(data: BatchSolveIn):
    result = batch_solve(data.trip_date, data.vehicle_type_filter)
    return result


# ===========================================================================
# DIRECTOR ENDPOINTS
# ===========================================================================

@router.post(
    "/trips/{trip_id}/director-approve",
    summary="Director approves priority elevation",
    description=(
        "Director digitally approves an elevation when the Admin Manager's "
        "biweekly quota is exhausted. One-time exception — does not restore quota."
    ),
)
def director_approve_elevation(trip_id: str, data: DirectorApprovalIn):
    result = approve_director_elevation(
        trip_id,
        director_id=data.director_id,
        admin_id=data.admin_id,
    )
    if not result["success"]:
        _raise(result)
    return result