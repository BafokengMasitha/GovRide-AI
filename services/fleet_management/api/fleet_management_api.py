"""
fleet_management/api/fleet_management_api.py
"""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from datetime import datetime
from typing import Optional

from fleet_management.models import (
    TripRequestIn, AdminApprovalIn, AllocationIn,
    TokenRequestIn, TokenMode, TripAuthIn,
)
from fleet_management.engines.trip_request_processor import (
    create_trip_request, get_trip, get_trips_by_user,
    get_trips_by_status, get_trips_by_ministry, get_trips_by_driver,
    EMPLOYEES, TRIP_REQUESTS,
)
from fleet_management.engines.heuristic_allocation_engine import (
    process_admin_decision, fleet_manager_override,
)
from fleet_management.engines.token_generator_engine import (
    get_token_for_employee, consume_token,
)
from fleet_management.engines.trip_lifecycle_engine import (
    start_trip, update_gps, driver_mark_arrived,
    employee_confirm_completion, get_trip_status,
)
from fleet_management.engines.driver_vehicle_state_manager import (
    get_fleet_availability_snapshot, update_vehicle_odometer,
    record_vehicle_service, update_driver_hours, reset_driver_hours_manually,
)
from fleet_management.engines.maintenance_wellbeing_engine import (
    run_full_fleet_health_check, get_maintenance_schedule, run_vehicle_maintenance_check,
)
from fleet_management.engines.dynamic_reallocation_engine import (
    handle_disruption, DisruptionType,
)
from fleet_management.engines.priority_policy_engine import (
    compute_priority_score, approve_director_elevation, get_admin_elevation_status,
)
from fleet_management.engines.standby_market_engine import get_provider_rankings
from fleet_management.engines.vehicle_suitability_module import (
    apply_suitability_to_trip, get_suitability_for_score,
)
from fleet_management.engines.optimization_engine import batch_solve

router = APIRouter(prefix="/fleet", tags=["Fleet Management"])


# ===========================================================================
# HELPER
# ===========================================================================

def _raise(result: dict) -> None:
    errors = result.get("errors", ["An unknown error occurred."])
    first_error = errors[0] if errors else "An unknown error occurred."
    if "not found" in first_error.lower():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=first_error)
    if ("not pending" in first_error.lower() or "cannot be" in first_error.lower()
            or "not allocated" in first_error.lower() or "not ongoing" in first_error.lower()
            or "not ready" in first_error.lower() or "not active" in first_error.lower()):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=first_error)
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=first_error)


# ===========================================================================
# REQUEST MODELS
# ===========================================================================

class GPSUpdateIn(BaseModel):
    latitude: float
    longitude: float

class DriverArrivalIn(BaseModel):
    driver_id: str
    end_km: Optional[float] = None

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

@router.post("/trips", status_code=status.HTTP_201_CREATED,
             summary="Submit a new trip request")
def submit_trip_request(data: TripRequestIn):
    result = create_trip_request(data)
    if not result["success"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["errors"])
    trip = result["trip"]
    return {
        "trip_id": trip.request_id, "status": trip.status,
        "message": "Trip request submitted successfully. Awaiting Admin Manager approval.",
    }


@router.post("/trips/{trip_id}/return", summary="Start the return leg of a return trip")
def start_return(trip_id: str, user_id: str):
    from fleet_management.engines.trip_lifecycle_engine import start_return_trip
    result = start_return_trip(trip_id, user_id)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.get("/trips/{trip_id}", summary="Get trip status and details")
def get_trip_details(trip_id: str):
    result = get_trip_status(trip_id)
    if not result["success"]:
        _raise(result)
    return result


@router.get("/trips/user/{user_id}", summary="Get all trips for an employee")
def get_employee_trips(user_id: str):
    trips = get_trips_by_user(user_id)
    return {
        "user_id": user_id, "total": len(trips),
        "trips": [{
            "trip_id": t.request_id, "user_id": t.user_id,
            "pickup_location": t.pickup_location, "destination": t.destination,
            "trip_date": t.trip_date, "purpose": t.purpose, "passengers": t.passengers,
            "status": t.status, "priority_score": t.priority_score,
            "vehicle_hint": t.vehicle_hint,
            "terrain_difficulty_score": t.terrain_difficulty_score,
            "assigned_vehicle_id": t.assigned_vehicle_id,
            "assigned_driver_id": t.assigned_driver_id,
            "token_id": t.token_id, "approved_by": t.approved_by,
            "rejection_reason": t.rejection_reason, "created_at": t.created_at,
        } for t in trips],
    }


@router.get("/trips/ministry/{ministry_id}", summary="Get all trips for a ministry")
def get_ministry_trips(ministry_id: str):
    trips = get_trips_by_ministry(ministry_id)
    return {
        "ministry_id": ministry_id, "total": len(trips),
        "trips": [{
            "trip_id": t.request_id, "user_id": t.user_id,
            "destination": t.destination, "pickup_location": t.pickup_location,
            "trip_date": t.trip_date, "purpose": t.purpose, "passengers": t.passengers,
            "status": t.status, "priority_score": t.priority_score,
            "vehicle_hint": t.vehicle_hint,
            "assigned_vehicle_id": t.assigned_vehicle_id,
            "assigned_driver_id": t.assigned_driver_id,
            "token_id": t.token_id, "approved_by": t.approved_by,
            "rejection_reason": t.rejection_reason, "created_at": t.created_at,
        } for t in trips],
    }


@router.get("/trips/status/{trip_status}", summary="Get all trips by status")
def get_trips_by_status_endpoint(trip_status: str):
    from fleet_management.models import TripStatus
    try:
        ts = TripStatus(trip_status)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status '{trip_status}'."
        )
    trips = get_trips_by_status(ts)
    return {
        "status": trip_status, "total": len(trips),
        "trips": [{
            "trip_id": t.request_id, "user_id": t.user_id,
            "destination": t.destination, "pickup_location": t.pickup_location,
            "trip_date": t.trip_date, "purpose": t.purpose, "passengers": t.passengers,
            "status": t.status, "priority_score": t.priority_score,
            "vehicle_hint": t.vehicle_hint,
            "assigned_vehicle_id": t.assigned_vehicle_id,
            "assigned_driver_id": t.assigned_driver_id,
            "token_id": t.token_id, "approved_by": t.approved_by,
            "rejection_reason": t.rejection_reason, "created_at": t.created_at,
        } for t in trips],
    }


@router.get("/trips/driver/{driver_id}", summary="Get all trips assigned to a driver")
def get_driver_trips(driver_id: str):
    trips = get_trips_by_driver(driver_id)
    return {
        "driver_id": driver_id, "total": len(trips),
        "trips": [{
            "trip_id": t.request_id, "user_id": t.user_id,
            "destination": t.destination, "pickup_location": t.pickup_location,
            "trip_date": t.trip_date, "purpose": t.purpose, "passengers": t.passengers,
            "status": t.status, "vehicle_hint": t.vehicle_hint,
            "assigned_vehicle_id": t.assigned_vehicle_id,
            "assigned_driver_id": t.assigned_driver_id,
            "token_id": t.token_id, "created_at": t.created_at,
        } for t in trips],
    }


@router.get("/users", summary="Get all users")
def get_all_users():
    from fleet_management.engines.heuristic_allocation_engine import (
        VEHICLE_POOL, DRIVER_POOL, ADMIN_MANAGERS, FLEET_MANAGERS
    )
    return {
        "employees":      [{"user_id": u.user_id, "name": u.name, "role": u.role, "ministry_id": u.ministry_id} for u in EMPLOYEES],
        "admin_managers": [{"user_id": u.user_id, "name": u.name, "role": u.role, "ministry_id": u.ministry_id} for u in ADMIN_MANAGERS],
        "fleet_managers": [{"user_id": u.user_id, "name": u.name, "role": u.role, "ministry_id": u.ministry_id} for u in FLEET_MANAGERS],
        "drivers":        [{"driver_id": d.driver_id, "name": d.name, "status": d.status} for d in DRIVER_POOL],
        "vehicles":       [{"vehicle_id": v.vehicle_id, "registration_number": v.registration_number, "vehicle_type": v.vehicle_type, "status": v.current_status, "capacity": v.capacity} for v in VEHICLE_POOL],
    }


@router.post("/trips/{trip_id}/token", summary="Request trip authentication token")
def request_trip_token(trip_id: str, data: TokenRequestIn):
    result = get_token_for_employee(data)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/trips/{trip_id}/confirm", summary="Employee confirms trip completion")
def confirm_trip_completion(trip_id: str, user_id: str):
    result = employee_confirm_completion(trip_id, user_id)
    if not result["success"]:
        _raise(result)
    return result


# ===========================================================================
# ADMIN MANAGER ENDPOINTS
# ===========================================================================

@router.patch("/trips/{trip_id}/approve", summary="Admin Manager approves or rejects a trip")
def approve_trip(trip_id: str, admin_id: str, data: AdminApprovalIn):
    result = process_admin_decision(trip_id, admin_id, data)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/trips/{trip_id}/elevate", summary="Request priority elevation for a trip")
def elevate_trip_priority(trip_id: str, data: ElevationRequestIn):
    result = compute_priority_score(
        trip_id, admin_id=data.admin_id, elevation_requested=data.elevation_requested,
    )
    if not result["success"]:
        _raise(result)
    return result


@router.get("/admin/{admin_id}/elevation-status", summary="Get admin elevation token status")
def get_elevation_status(admin_id: str):
    return get_admin_elevation_status(admin_id)


# ===========================================================================
# DRIVER ENDPOINTS
# ===========================================================================

@router.post("/trips/{trip_id}/start", summary="Driver authenticates to start trip")
def start_trip_endpoint(trip_id: str, data: TripAuthIn):
    result = start_trip(trip_id, data.token_value, start_km=data.start_km)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/trips/{trip_id}/gps", summary="Update live GPS coordinates")
def update_trip_gps(trip_id: str, data: GPSUpdateIn):
    result = update_gps(trip_id, data.latitude, data.longitude)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/trips/{trip_id}/arrived", summary="Driver marks arrival at destination")
def mark_arrived(trip_id: str, data: DriverArrivalIn):
    result = driver_mark_arrived(trip_id, data.driver_id, end_km=data.end_km)
    if not result["success"]:
        _raise(result)
    return result


# ===========================================================================
# FLEET MANAGER ENDPOINTS
# ===========================================================================

@router.patch("/trips/{trip_id}/override", summary="Fleet Manager overrides vehicle/driver allocation")
def override_allocation(trip_id: str, data: AllocationIn):
    result = fleet_manager_override(trip_id, data)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/trips/{trip_id}/disrupt", summary="Report a disruption event")
def report_disruption(trip_id: str, data: DisruptionIn):
    result = handle_disruption(trip_id, data.disruption_type)
    if not result["success"]:
        _raise(result)
    return result


@router.get("/fleet/snapshot", summary="Get fleet availability snapshot")
def fleet_snapshot():
    return get_fleet_availability_snapshot()


@router.get("/fleet/maintenance", summary="Get vehicle maintenance schedule")
def maintenance_schedule():
    return get_maintenance_schedule()


@router.post("/fleet/health-check", summary="Run full fleet health check")
def fleet_health_check():
    return run_full_fleet_health_check()


@router.post("/fleet/maintenance-check", summary="Run vehicle maintenance check")
def vehicle_maintenance_check():
    return run_vehicle_maintenance_check()


@router.get("/trips/{trip_id}/providers", summary="Get ranked standby provider list")
def get_ranked_providers(trip_id: str, data: ProviderRankingIn):
    result = get_provider_rankings(trip_id, data.pickup_latitude, data.pickup_longitude)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/fleet/vehicles/odometer", summary="Update vehicle odometer after trip")
def update_odometer(data: OdometerUpdateIn):
    result = update_vehicle_odometer(data.vehicle_id, data.km_travelled)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/fleet/vehicles/service", summary="Record a vehicle service")
def record_service(data: ServiceRecordIn):
    result = record_vehicle_service(data.vehicle_id)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/fleet/drivers/hours", summary="Update driver hours after trip")
def update_hours(data: DriverHoursUpdateIn):
    result = update_driver_hours(data.driver_id, data.hours_driven)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/fleet/drivers/reset-hours", summary="Manually reset driver hours")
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


@router.post("/trips/{trip_id}/suitability", summary="Apply terrain suitability to a trip")
def apply_terrain_suitability(trip_id: str, data: SuitabilityApplyIn):
    result = apply_suitability_to_trip(trip_id, data.terrain_difficulty_score)
    if not result["success"]:
        _raise(result)
    return result


@router.get("/suitability/{score}", summary="Get vehicle suitability for a terrain score")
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
        "Runs the MILP solver across all pending trips for a given date. "
        "Globally reassigns vehicles and drivers, regenerates tokens for "
        "reassigned trips, and notifies all affected employees and drivers."
    ),
)
def run_batch_optimization(data: BatchSolveIn):
    return batch_solve(data.trip_date, data.vehicle_type_filter)


@router.get(
    "/optimization/last-result",
    summary="Fleet Manager — latest optimization result",
    description=(
        "Returns the most recent optimization run showing which trips were "
        "reassigned and which remained unchanged. Use this to verify the "
        "optimizer is working correctly from the Fleet Manager dashboard."
    ),
)
def get_last_optimization_result():
    from fleet_management.engines.dynamic_reallocation_engine import _LAST_OPTIMIZATION_RESULT
    result = _LAST_OPTIMIZATION_RESULT
    if not result.get("triggered_at"):
        return {
            "message":      "No optimization has been run yet.",
            "triggered_at": None,
            "reassigned":   [],
            "unchanged":    [],
            "total_trips":  0,
        }
    return result


@router.get(
    "/fleet/fuel-anomalies",
    summary="Fleet Manager — recent fuel anomalies",
    description=(
        "Returns recent fuel-anomaly AIPredictions sorted newest-first. "
        "Each row carries the observed L/100km, the per-vehicle baseline, "
        "the deviation %, and a recommendation. See "
        "fuel_anomaly_engine.py for the methodology (rolling 30-trip "
        "median + MAD-z outlier test, three severity tiers)."
    ),
)
def list_fuel_anomalies(limit: int = 50):
    from database.schema import SessionLocal, AIPrediction
    db = SessionLocal()
    try:
        rows = (
            db.query(AIPrediction)
              .filter(AIPrediction.prediction_type == "fuel_anomaly")
              .order_by(AIPrediction.created_at.desc())
              .limit(limit)
              .all()
        )
        return {
            "anomalies": [{
                "id":           r.id,
                "trip_id":      r.trip_id,
                "vehicle_id":   r.vehicle_id,
                "severity":     r.severity,
                "title":        r.title,
                "description":  r.description,
                "data":         r.extra_data,
                "created_at":   r.created_at,
            } for r in rows],
            "total": len(rows),
        }
    finally:
        db.close()


@router.post(
    "/fleet/fuel-baselines/recompute",
    summary="Fleet Manager — recompute every vehicle's fuel baseline",
)
def recompute_fuel_baselines():
    from fleet_management.engines.fuel_anomaly_engine import recompute_baselines_for_fleet
    return recompute_baselines_for_fleet()


# ── Driver status toggle (Fleet Manager only) ────────────────────────────────
class DriverStatusUpdateIn(BaseModel):
    status: str          # "available" | "off_duty" | "suspended"
    fleet_manager_id: Optional[str] = None


@router.patch(
    "/fleet/drivers/{driver_id}/status",
    summary="Fleet Manager — activate / deactivate a driver",
    description=(
        "Flips a driver between 'available' and 'off_duty' (or marks "
        "'suspended'). Used by the per-district driver-management view "
        "to bring a standby driver online when the active pool is "
        "exhausted in that district."
    ),
)
def update_driver_status(driver_id: str, data: DriverStatusUpdateIn):
    target = (data.status or "").lower().strip()
    if target not in {"available", "off_duty", "suspended"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid status '{target}'. Expected one of: "
                   "available, off_duty, suspended.",
        )
    from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL
    from fleet_management.models import DriverStatus
    from database.db_loaders import sync_driver_status

    drv = next((d for d in DRIVER_POOL if d.driver_id == driver_id), None)
    if not drv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Driver '{driver_id}' not found.")
    if drv.status == DriverStatus.ON_TRIP:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Driver is currently on a trip and cannot be reassigned.",
        )

    new_status = DriverStatus(target)
    drv.status = new_status
    sync_driver_status(driver_id, new_status, drv.current_vehicle_id)
    return {
        "success":   True,
        "driver_id": driver_id,
        "name":      drv.name,
        "status":    new_status.value,
        "district":  getattr(drv, "district", None),
    }


# ===========================================================================
# DIRECTOR ENDPOINTS
# ===========================================================================

@router.post("/trips/{trip_id}/director-approve", summary="Director approves priority elevation")
def director_approve_elevation(trip_id: str, data: DirectorApprovalIn):
    result = approve_director_elevation(
        trip_id, director_id=data.director_id, admin_id=data.admin_id,
    )
    if not result["success"]:
        _raise(result)
    return result


# ===========================================================================
# ROUTINE TRIPS ENDPOINTS
# ===========================================================================

from fleet_management.engines.routine_trips_engine import (
    create_template, deactivate_template, submit_routine_trip, get_all_templates,
)


class RoutineTemplateIn(BaseModel):
    ministry_id:           str
    admin_id:              str
    name:                  str
    description:           Optional[str] = ""
    pickup_district:       Optional[str] = "maseru"
    destination_district:  str
    destination_hint:      str
    purpose_template:      str
    default_passengers:    Optional[int] = 1
    max_passengers:        Optional[int] = 4
    vehicle_hint_override: Optional[str] = None
    allowed_user_ids:      Optional[list[str]] = []


class RoutineTripIn(BaseModel):
    template_id: str
    user_id:     str
    trip_date:   str
    passengers:  Optional[int] = None
    notes:       Optional[str] = None


@router.post("/routine-templates", status_code=status.HTTP_201_CREATED,
             summary="Admin Manager creates a routine trip template")
def create_routine_template(data: RoutineTemplateIn):
    result = create_template(data.model_dump())
    if not result["success"]:
        _raise(result)
    return result


@router.delete("/routine-templates/{template_id}", status_code=status.HTTP_200_OK,
               summary="Deactivate a routine trip template")
def deactivate_routine_template(template_id: str, admin_id: str):
    result = deactivate_template(template_id, admin_id)
    if not result["success"]:
        _raise(result)
    return result


@router.post("/trips/routine", status_code=status.HTTP_201_CREATED,
             summary="Employee submits a routine trip")
def submit_routine_trip_endpoint(data: RoutineTripIn):
    result = submit_routine_trip(data.model_dump())
    if not result["success"]:
        _raise(result)
    return result


@router.get("/routine-templates/{ministry_id}", status_code=status.HTTP_200_OK,
            summary="Get all routine templates for a ministry")
def list_routine_templates(ministry_id: str):
    templates = get_all_templates(ministry_id)
    return {"templates": templates, "total": len(templates), "ministry_id": ministry_id}


# ===========================================================================
# FLEET MANAGER — VEHICLE CRUD
# ===========================================================================

from fleet_management.models import VehicleCreateIn, VehicleUpdateIn
from fleet_management.engines.vehicle_crud_engine import (
    add_vehicle as _add_vehicle, update_vehicle as _update_vehicle,
    remove_vehicle as _remove_vehicle, list_vehicles as _list_vehicles,
)


def _serialize_vehicle(v) -> dict:
    return {
        "vehicle_id":               v.vehicle_id,
        "registration_number":      v.registration_number,
        "vehicle_type":             v.vehicle_type.value if hasattr(v.vehicle_type, "value") else v.vehicle_type,
        "fuel_type":                v.fuel_type.value if hasattr(v.fuel_type, "value") else v.fuel_type,
        "capacity":                 v.capacity,
        "current_status":           v.current_status.value if hasattr(v.current_status, "value") else v.current_status,
        "readiness_score":          v.readiness_score,
        "odometer_km":              v.odometer_km,
        "last_service_odometer_km": v.last_service_odometer_km,
        "km_since_service":         v.odometer_km - v.last_service_odometer_km,
        "manufacture_date":         v.manufacture_date,
        "last_service_date":        v.last_service_date,
        "location":                 v.location,
        "is_deluxe":                v.is_deluxe,
        "is_government":            v.is_government,
        "normal_fuel_usage_per_100km": v.normal_fuel_usage_per_100km,
        "service_interval_km":      v.service_interval_km,
        "current_latitude":         v.current_latitude,
        "current_longitude":        v.current_longitude,
        "notes":                    v.notes,
        "enrolled_at":              v.enrolled_at,
        "enrolled_by":              v.enrolled_by,
    }


@router.get("/vehicles", summary="List all vehicles (Fleet Manager view)")
def list_all_vehicles():
    vehicles = _list_vehicles()
    return {"total": len(vehicles), "vehicles": [_serialize_vehicle(v) for v in vehicles]}


@router.post("/vehicles", status_code=status.HTTP_201_CREATED,
             summary="Add a new vehicle to the fleet")
def create_vehicle(data: VehicleCreateIn):
    result = _add_vehicle(data)
    if not result["success"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["errors"])
    return {"message": "Vehicle registered successfully.", "vehicle": _serialize_vehicle(result["vehicle"])}


@router.patch("/vehicles/{vehicle_id}", summary="Edit an existing vehicle")
def edit_vehicle(vehicle_id: str, data: VehicleUpdateIn):
    result = _update_vehicle(vehicle_id, data)
    if not result["success"]:
        errors = result.get("errors", ["Update failed."])
        msg = errors[0] if errors else "Update failed."
        code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=msg)
    return {"message": f"Vehicle {vehicle_id} updated successfully.",
            "vehicle": _serialize_vehicle(result["vehicle"])}


@router.delete("/vehicles/{vehicle_id}", summary="Remove a vehicle from the fleet")
def delete_vehicle(vehicle_id: str, fleet_manager_id: Optional[str] = None, force: bool = False):
    result = _remove_vehicle(vehicle_id, fleet_manager_id=fleet_manager_id, force=force)
    if not result["success"]:
        errors = result.get("errors", ["Removal failed."])
        msg = errors[0] if errors else "Removal failed."
        if "not found" in msg.lower():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=msg)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=msg)
    return {"message": f"Vehicle {vehicle_id} removed from fleet.", "vehicle_id": vehicle_id}