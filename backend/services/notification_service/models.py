"""
notification_service/models.py
-------------------------------
All Pydantic models and enums for the Notification Service.

Design reference:
  "The Notification Service is a lightweight microservice responsible for
   sending essential system messages to employees, drivers, fleet managers,
   and private providers. It acts as a simple delivery layer that sends
   outgoing notifications on behalf of other microservices."

  Required fields per design:
    - Recipient
    - Message content
    - Delivery channel (SMS, email, in-app)

  Log stores per design:
    - Recipient
    - Message type
    - Timestamp
    - Delivered or failed status
"""

from pydantic import BaseModel, Field
from typing import Optional
from enum import Enum
from datetime import datetime


# ===========================================================================
# ENUMS
# ===========================================================================

class DeliveryChannel(str, Enum):
    """
    The three delivery channels supported by the Notification Service.
    Design reference: "SMS gateway, Email provider, In-app notification publisher"
    """
    SMS    = "sms"
    EMAIL  = "email"
    IN_APP = "in_app"


class DeliveryStatus(str, Enum):
    """
    Outcome of a delivery attempt.
    Design reference: "Delivered or failed status"
    """
    DELIVERED = "delivered"
    FAILED    = "failed"


class MessageType(str, Enum):
    """
    The type of notification being sent.
    Maps to every event in the fleet management lifecycle that triggers
    a notification to employees, drivers, fleet managers, or providers.
    """
    # Trip lifecycle
    TRIP_APPROVED          = "trip_approved"
    TRIP_REJECTED          = "trip_rejected"
    TRIP_ALLOCATED         = "trip_allocated"
    TRIP_STARTED           = "trip_started"
    TRIP_ARRIVED           = "trip_arrived"
    TRIP_COMPLETED         = "trip_completed"

    # Token
    TOKEN_ISSUED           = "token_issued"

    # Disruptions
    DISRUPTION_REPORTED    = "disruption_reported"
    VEHICLE_BREAKDOWN      = "vehicle_breakdown"
    DRIVER_EMERGENCY       = "driver_emergency"
    REALLOCATION_DONE      = "reallocation_done"

    # Standby / provider
    STANDBY_ASSIGNED       = "standby_assigned"
    STANDBY_CODE_ISSUED    = "standby_code_issued"

    # Fleet / maintenance
    MAINTENANCE_DUE        = "maintenance_due"
    DRIVER_HOURS_WARNING   = "driver_hours_warning"
    VEHICLE_LOCKED         = "vehicle_locked"
    DRIVER_SUSPENDED       = "driver_suspended"

    # Admin / priority
    ELEVATION_GRANTED      = "elevation_granted"
    DIRECTOR_SIGNATURE_REQ = "director_signature_required"

    # General
    GENERAL                = "general"


# ===========================================================================
# REQUEST MODEL
# ===========================================================================

class NotificationRequest(BaseModel):
    """
    Inbound notification request from another microservice.

    Design reference:
      "Receive a notification request from another microservice."
      "Validates required fields: Recipient, Message content,
       Delivery channel (SMS, email, in-app)"

    Fields:
      recipient_id      -- user/driver/provider ID (for in-app routing)
      recipient_contact -- phone number (SMS) or email address (Email)
                           Not required for in-app (looked up by recipient_id)
      message_type      -- category of notification (for logging)
      message           -- the actual message body to send
      channel           -- which delivery channel to use
      trip_id           -- optional reference to a related trip
      sender_service    -- which microservice is sending this (for logs)
    """
    recipient_id:      str             = Field(..., description="User/driver/provider ID")
    recipient_contact: Optional[str]   = Field(None,  description="Phone number or email address")
    message_type:      MessageType     = Field(..., description="Category of notification")
    message:           str             = Field(..., description="Notification message body")
    channel:           DeliveryChannel = Field(..., description="Delivery channel: sms, email, in_app")
    trip_id:           Optional[str]   = Field(None,  description="Related trip ID if applicable")
    sender_service:    str             = Field("fleet_management", description="Calling microservice name")


# ===========================================================================
# RESPONSE MODEL
# ===========================================================================

class NotificationResponse(BaseModel):
    """
    Response returned to the calling microservice after delivery attempt.

    Design reference:
      "Return a basic success/failure response."
      "Output to Original Microservice" (diagram)
    """
    success:       bool
    notification_id: str
    recipient_id:  str
    channel:       DeliveryChannel
    status:        DeliveryStatus
    message:       str
    errors:        list[str] = []


# ===========================================================================
# LOG MODEL
# ===========================================================================

class NotificationLog(BaseModel):
    """
    Persisted record of a notification delivery attempt.

    Design reference (Log Manager stores):
      - Recipient
      - Message type
      - Timestamp
      - Delivered or failed status
    """
    notification_id:   str
    recipient_id:      str
    recipient_contact: Optional[str]
    message_type:      MessageType
    message:           str
    channel:           DeliveryChannel
    status:            DeliveryStatus
    timestamp:         datetime
    trip_id:           Optional[str]   = None
    sender_service:    str             = "unknown"
    error_detail:      Optional[str]   = None