"""
maintenance_service/api/maintenance_api.py
--------------------------------------------
FastAPI router for the Maintenance Service.

Endpoints:
  GET  /maintenance/tasks              -- all tasks (open + completed)
  GET  /maintenance/tasks/open         -- only open/in-progress tasks
  POST /maintenance/tasks/{id}/complete -- complete a task, unlock vehicle
  GET  /maintenance/tasks/{id}         -- single task
  POST /maintenance/check              -- run full fleet mileage check
  GET  /maintenance/records            -- completed maintenance records
  GET  /maintenance/summary            -- dashboard summary
  GET  /maintenance/health             -- health check
"""

from fastapi import APIRouter, HTTPException, status

from maintenance_service.models import TaskCompleteRequest
from maintenance_service.engines.maintenance_task_manager import (
    complete_task,
    get_all_tasks,
    get_open_tasks,
    get_task_by_id,
    get_all_records,
    get_maintenance_summary,
)
from maintenance_service.engines.mileage_monitoring_engine import run_full_mileage_check


router = APIRouter(prefix="/maintenance", tags=["Maintenance Service"])


# ===========================================================================
# TASK ENDPOINTS
# ===========================================================================

@router.get(
    "/tasks",
    status_code=status.HTTP_200_OK,
    summary="Get all maintenance tasks",
)
def list_tasks():
    tasks = get_all_tasks()
    return {
        "tasks": [t.model_dump() for t in tasks],
        "total": len(tasks),
    }


@router.get(
    "/tasks/open",
    status_code=status.HTTP_200_OK,
    summary="Get open and in-progress maintenance tasks",
)
def list_open_tasks():
    tasks = get_open_tasks()
    return {
        "tasks": [t.model_dump() for t in tasks],
        "total": len(tasks),
    }


@router.get(
    "/tasks/{task_id}",
    status_code=status.HTTP_200_OK,
    summary="Get a single maintenance task",
)
def get_task(task_id: str):
    task = get_task_by_id(task_id)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found.",
        )
    return task.model_dump()


@router.post(
    "/tasks/{task_id}/complete",
    status_code=status.HTTP_200_OK,
    summary="Complete a maintenance task",
    description=(
        "Fleet Manager marks a maintenance task as complete. "
        "Vehicle is unlocked (set to AVAILABLE) and service odometer is reset. "
        "Maintenance record is created for audit. "
        "Notifications sent to Fleet Manager confirming completion."
    ),
)
def complete_maintenance_task(task_id: str, request: TaskCompleteRequest):
    result = complete_task(task_id, request)

    if not result["success"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=result["errors"][0] if result["errors"] else "Could not complete task.",
        )

    # Notify fleet managers that vehicle is back online
    if result.get("vehicle_unlocked") and result.get("vehicle_id"):
        try:
            from fleet_management.engines.heuristic_allocation_engine import (
                VEHICLE_POOL, FLEET_MANAGERS
            )
            from fleet_management.engines.notification_helper import notify

            vehicle = next(
                (v for v in VEHICLE_POOL if v.vehicle_id == result["vehicle_id"]), None
            )
            if vehicle:
                for fm in FLEET_MANAGERS:
                    notify(
                        recipient_id = fm.user_id,
                        message_type = "maintenance_due",
                        message      = (
                            f"Vehicle {vehicle.registration_number} has been serviced and "
                            f"is now available for allocation. "
                            f"Task {task_id} completed by {request.completed_by}."
                        ),
                    )
        except Exception:
            pass

    return result


# ===========================================================================
# FLEET CHECK
# ===========================================================================

@router.post(
    "/check",
    status_code=status.HTTP_200_OK,
    summary="Run full fleet mileage and driver hours check",
    description=(
        "Checks all vehicles against the 10,000km service interval "
        "and all drivers against the 60-hour biweekly limit. "
        "Creates maintenance tasks and locks vehicles/suspends drivers as needed."
    ),
)
def run_check():
    return run_full_mileage_check()


# ===========================================================================
# RECORDS AND SUMMARY
# ===========================================================================

@router.get(
    "/records",
    status_code=status.HTTP_200_OK,
    summary="Get all completed maintenance records",
)
def list_records():
    records = get_all_records()
    return {
        "records": [r.model_dump() for r in records],
        "total":   len(records),
    }


@router.get(
    "/summary",
    status_code=status.HTTP_200_OK,
    summary="Get maintenance dashboard summary",
)
def maintenance_summary():
    return get_maintenance_summary()


@router.get(
    "/health",
    status_code=status.HTTP_200_OK,
    summary="Maintenance service health check",
)
def health():
    summary = get_maintenance_summary()
    return {
        "service":      "GovRide Maintenance Service",
        "status":       "healthy",
        "open_tasks":   summary["open"],
        "total_records": summary["total_records"],
        "thresholds": {
            "vehicle_warning_km":  8000,
            "vehicle_lock_km":     10000,
            "driver_warning_hours": 50,
            "driver_lock_hours":    60,
        },
    }