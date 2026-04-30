"""
maintenance_service/models.py
-------------------------------
All Pydantic models and enums for the Maintenance Service.

Design reference:
  "Maintenance Task Manager:
   - Creates a maintenance task when maintenance is due
   - Marks the vehicle as Maintenance-Locked (unavailable for allocation)
   - Sends maintenance notifications and task details to the Fleet Manager
   - Receives maintenance completion updates from the Fleet Manager
   - Restores the vehicle to active status after maintenance is confirmed"

Task lifecycle:
  OPEN -> IN_PROGRESS -> COMPLETED

Task types:
  SCHEDULED_SERVICE  — triggered at 10,000km service interval (primary)
  DRIVER_HOURS       — triggered when driver exceeds biweekly hours limit
  INSPECTION         — manually created by Fleet Manager
  REPAIR             — manually created for unplanned repairs
"""

from pydantic import BaseModel, Field
from typing import Optional
from enum import Enum
from datetime import datetime


# ===========================================================================
# ENUMS
# ===========================================================================

class TaskStatus(str, Enum):
    OPEN        = "open"         # Created, awaiting Fleet Manager action
    IN_PROGRESS = "in_progress"  # Fleet Manager acknowledged
    COMPLETED   = "completed"    # Service done, vehicle unlocked


class TaskType(str, Enum):
    SCHEDULED_SERVICE = "scheduled_service"  # 10,000km service interval
    DRIVER_HOURS      = "driver_hours"       # Driver hours limit exceeded
    INSPECTION        = "inspection"         # Manual inspection
    REPAIR            = "repair"             # Unplanned repair


# ===========================================================================
# MAINTENANCE TASK
# ===========================================================================

class MaintenanceTask(BaseModel):
    """
    A single maintenance task created by the Maintenance Task Manager.

    Design reference:
      "Creates a maintenance task when maintenance is due"
      "Marks the vehicle as Maintenance-Locked"
      "Receives maintenance completion updates from the Fleet Manager"
      "Restores the vehicle to active status after maintenance is confirmed"
    """
    task_id:          str
    vehicle_id:       Optional[str]   = None   # None for driver tasks
    driver_id:        Optional[str]   = None   # None for vehicle tasks
    task_type:        TaskType
    status:           TaskStatus      = TaskStatus.OPEN

    # Mileage context
    km_at_trigger:    Optional[float] = None   # Odometer when task was created
    km_since_service: Optional[float] = None   # km since last service at trigger
    threshold_km:     Optional[float] = None

    # Completion
    completed_by:     Optional[str]   = None   # Fleet Manager user ID
    completed_at:     Optional[datetime] = None
    notes:            Optional[str]   = None   # Fleet Manager notes on completion

    # Metadata
    created_at:       datetime        = Field(default_factory=datetime.now)
    message:          str             = ""     # Human-readable reason for task


class MaintenanceRecord(BaseModel):
    """
    Stored record of a completed maintenance event.
    Created when a task is marked complete.

    Design reference:
      "Stores history, updates availability, sends notifications"
      "Outputs and Storage"
    """
    record_id:        str
    task_id:          str
    vehicle_id:       Optional[str]   = None
    driver_id:        Optional[str]   = None
    task_type:        TaskType
    completed_by:     str
    completed_at:     datetime        = Field(default_factory=datetime.now)
    km_at_service:    Optional[float] = None   # Odometer at completion
    notes:            Optional[str]   = None


# ===========================================================================
# REQUEST / RESPONSE SCHEMAS
# ===========================================================================

class TaskCompleteRequest(BaseModel):
    """Payload to mark a maintenance task as complete."""
    completed_by: str
    notes:        Optional[str]   = None
    km_at_service: Optional[float] = None  # Current odometer reading at service