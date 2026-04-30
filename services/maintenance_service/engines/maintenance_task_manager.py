"""
maintenance_service/engines/maintenance_task_manager.py
---------------------------------------------------------
Responsible for:
  1. Creating maintenance tasks when the Mileage Monitoring Engine
     detects a vehicle is due or overdue for service
  2. Locking the vehicle (VehicleStatus.MAINTENANCE)
  3. Notifying the Fleet Manager
  4. Handling task completion — unlocking vehicle, updating service odometer
  5. Storing maintenance records for audit

Design reference:
  "Maintenance Task Manager:
   - Creates a maintenance task when maintenance is due
   - Marks the vehicle as Maintenance-Locked (unavailable for allocation)
   - Sends maintenance notifications and task details to the Fleet Manager
   - Receives maintenance completion updates from the Fleet Manager
   - Restores the vehicle to active status after maintenance is confirmed"

  Flow:
    Mileage Monitoring Engine detects due/overdue
      -> Maintenance Task Manager creates task
      -> Vehicle locked
      -> Fleet Manager notified
      -> Fleet Manager performs maintenance
      -> Fleet Manager marks complete
      -> Vehicle unlocked, record saved, notifications sent

In-memory storage:
  Production: replace MAINTENANCE_TASKS and MAINTENANCE_RECORDS with DB tables.
"""

import logging
from datetime import datetime
from uuid import uuid4
from typing import Optional

from maintenance_service.models import (
    MaintenanceTask,
    MaintenanceRecord,
    TaskStatus,
    TaskType,
    TaskCompleteRequest,
)

logger = logging.getLogger(__name__)


# ===========================================================================
# DB-BACKED STORES
# ===========================================================================

MAINTENANCE_TASKS:   list[MaintenanceTask]   = []
MAINTENANCE_RECORDS: list[MaintenanceRecord] = []
_MAINT_LOADED = False

def _ensure_maint_loaded():
    global _MAINT_LOADED
    if _MAINT_LOADED:
        return
    try:
        from database.db_loaders import load_maintenance_tasks
        active = load_maintenance_tasks(open_only=True)
        MAINTENANCE_TASKS.extend(active)
    except Exception as exc:
        logger.warning(f"[Maint] Could not load tasks from DB: {exc}")
    _MAINT_LOADED = True


# ===========================================================================
# HELPERS
# ===========================================================================

def _task_id() -> str:
    return f"MT-{uuid4().hex[:8].upper()}"


def _record_id() -> str:
    return f"MR-{uuid4().hex[:8].upper()}"


def _has_open_task(vehicle_id: str) -> bool:
    """Returns True if this vehicle already has an open/in-progress task."""
    return any(
        t for t in MAINTENANCE_TASKS
        if t.vehicle_id == vehicle_id
        and t.status in (TaskStatus.OPEN, TaskStatus.IN_PROGRESS)
    )


# ===========================================================================
# TASK CREATION
# ===========================================================================

def create_vehicle_maintenance_task(
    vehicle_id:       str,
    vehicle_reg:      str,
    task_type:        TaskType,
    km_at_trigger:    float,
    km_since_service: float,
    message:          str,
) -> Optional[MaintenanceTask]:
    """
    Creates a maintenance task for a vehicle.

    Design reference:
      "Creates a maintenance task when maintenance is due"
      "Marks the vehicle as Maintenance-Locked (unavailable for allocation)"

    Deduplication: if an open task already exists for this vehicle,
    no new task is created — avoids flooding the Fleet Manager.

    Returns the created task, or None if a task already exists.
    """
    if _has_open_task(vehicle_id):
        logger.info(
            f"[TaskManager] Vehicle {vehicle_id} already has an open task — skipping."
        )
        return None

    task = MaintenanceTask(
        task_id          = _task_id(),
        vehicle_id       = vehicle_id,
        task_type        = task_type,
        status           = TaskStatus.OPEN,
        km_at_trigger    = km_at_trigger,
        km_since_service = km_since_service,
        message          = message,
    )
    MAINTENANCE_TASKS.append(task)
    try:
        from database.db_loaders import persist_maintenance_task
        persist_maintenance_task(task)
    except Exception as _exc:
        logger.warning(f"[Maint] persist_maintenance_task failed: {_exc}")

    logger.info(
        f"[TaskManager] Created task {task.task_id} — "
        f"Vehicle: {vehicle_reg} | Type: {task_type.value} | "
        f"{km_since_service:.0f}km since service"
    )

    return task


def create_driver_hours_task(
    driver_id:   str,
    driver_name: str,
    hours:       float,
) -> Optional[MaintenanceTask]:
    """
    Creates a task when a driver exceeds the biweekly hours limit.
    """
    # Check for existing open driver task
    existing = any(
        t for t in MAINTENANCE_TASKS
        if t.driver_id == driver_id
        and t.status in (TaskStatus.OPEN, TaskStatus.IN_PROGRESS)
    )
    if existing:
        return None

    task = MaintenanceTask(
        task_id   = _task_id(),
        driver_id = driver_id,
        task_type = TaskType.DRIVER_HOURS,
        status    = TaskStatus.OPEN,
        message   = (
            f"Driver {driver_name} has reached {hours:.1f} hours this biweekly period. "
            f"EU limit of 60 hours exceeded. Driver is suspended until hours reset."
        ),
    )
    MAINTENANCE_TASKS.append(task)
    try:
        from database.db_loaders import persist_maintenance_task
        persist_maintenance_task(task)
    except Exception as _exc:
        logger.warning(f"[Maint] persist_maintenance_task failed: {_exc}")

    logger.info(
        f"[TaskManager] Created driver hours task {task.task_id} — "
        f"Driver: {driver_name} | {hours:.1f}h driven"
    )

    return task


# ===========================================================================
# TASK COMPLETION
# ===========================================================================

def complete_task(task_id: str, request: TaskCompleteRequest) -> dict:
    """
    Marks a maintenance task as complete.

    Design reference:
      "Fleet Manager Performs Maintenance → Maintenance Completed"
      "Maintenance Task Manager Completion Handling"
      "Vehicle Unlocked and Active"
      "Maintenance Record Saved"
      "Stores history, updates availability, sends notifications"

    Steps:
      1. Find and validate the task
      2. Mark task as COMPLETED
      3. If vehicle task: unlock vehicle, update service odometer
      4. Create maintenance record
      5. Send notifications
    """
    task = next((t for t in MAINTENANCE_TASKS if t.task_id == task_id), None)
    if not task:
        return {"success": False, "errors": [f"Task '{task_id}' not found."]}

    if task.status == TaskStatus.COMPLETED:
        return {"success": False, "errors": [f"Task '{task_id}' is already completed."]}

    # Mark task complete
    task.status       = TaskStatus.COMPLETED
    task.completed_by = request.completed_by
    task.completed_at = datetime.now()
    task.notes        = request.notes

    vehicle_unlocked = False
    vehicle_id       = task.vehicle_id

    # Unlock vehicle and update service odometer
    if vehicle_id:
        from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL
        from fleet_management.models import VehicleStatus
        from fleet_management.engines.driver_vehicle_state_manager import compute_vehicle_readiness

        vehicle = next((v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id), None)
        if vehicle:
            vehicle.current_status = VehicleStatus.AVAILABLE
            # Update service odometer — use provided km or current odometer
            new_service_km = request.km_at_service or vehicle.odometer_km
            vehicle.last_service_odometer_km = new_service_km
            vehicle.last_service_date        = datetime.now()
            vehicle.readiness_score          = compute_vehicle_readiness(vehicle)
            vehicle_unlocked = True

            logger.info(
                f"[TaskManager] Vehicle {vehicle_id} unlocked. "
                f"Service odometer reset to {new_service_km:.0f}km. "
                f"New readiness: {vehicle.readiness_score:.2f}"
            )

    # Create maintenance record
    record = MaintenanceRecord(
        record_id    = _record_id(),
        task_id      = task_id,
        vehicle_id   = vehicle_id,
        driver_id    = task.driver_id,
        task_type    = task.task_type,
        completed_by = request.completed_by,
        km_at_service = request.km_at_service,
        notes        = request.notes,
    )
    MAINTENANCE_RECORDS.append(record)
    try:
        from database.db_loaders import persist_maintenance_record
        persist_maintenance_record(record)
    except Exception as _exc:
        logger.warning(f"[Maint] persist_maintenance_record failed: {_exc}")

    logger.info(
        f"[TaskManager] Task {task_id} completed by {request.completed_by}. "
        f"Record: {record.record_id}"
    )

    return {
        "success":          True,
        "task_id":          task_id,
        "record_id":        record.record_id,
        "vehicle_unlocked": vehicle_unlocked,
        "vehicle_id":       vehicle_id,
        "message": (
            f"Maintenance task {task_id} completed. "
            f"{'Vehicle unlocked and available for allocation.' if vehicle_unlocked else ''}"
        ),
    }


# ===========================================================================
# RETRIEVAL
# ===========================================================================

def get_all_tasks() -> list[MaintenanceTask]:
    """Returns all tasks, most recent first."""
    return sorted(MAINTENANCE_TASKS, key=lambda t: t.created_at, reverse=True)


def get_open_tasks() -> list[MaintenanceTask]:
    """Returns only open and in-progress tasks."""
    return [
        t for t in MAINTENANCE_TASKS
        if t.status in (TaskStatus.OPEN, TaskStatus.IN_PROGRESS)
    ]


def get_task_by_id(task_id: str) -> Optional[MaintenanceTask]:
    return next((t for t in MAINTENANCE_TASKS if t.task_id == task_id), None)


def get_all_records() -> list[MaintenanceRecord]:
    """Returns all maintenance records, most recent first."""
    return sorted(MAINTENANCE_RECORDS, key=lambda r: r.completed_at, reverse=True)


def get_maintenance_summary() -> dict:
    """Returns a summary for the Fleet Manager dashboard."""
    tasks   = MAINTENANCE_TASKS
    records = MAINTENANCE_RECORDS
    open_t  = [t for t in tasks if t.status == TaskStatus.OPEN]
    ip_t    = [t for t in tasks if t.status == TaskStatus.IN_PROGRESS]
    done_t  = [t for t in tasks if t.status == TaskStatus.COMPLETED]

    return {
        "total_tasks":       len(tasks),
        "open":              len(open_t),
        "in_progress":       len(ip_t),
        "completed":         len(done_t),
        "total_records":     len(records),
        "tasks":             [t.model_dump() for t in get_all_tasks()],
        "records":           [r.model_dump() for r in get_all_records()],
    }