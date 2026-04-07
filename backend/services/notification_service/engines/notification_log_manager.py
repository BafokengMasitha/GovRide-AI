"""
notification_service/engines/notification_log_manager.py
----------------------------------------------------------
Responsible for:
  1. Saving basic logs of sent notifications
  2. Storing: recipient, message type, timestamp, delivered/failed status
  3. Providing log retrieval for administrators and troubleshooting

Design reference:
  "Notification Log Manager:
   - Saves basic logs of sent notifications
   - Stores:
       Recipient
       Message type
       Timestamp
       Delivered or failed status
   - Used for reference by administrators and troubleshooting"
"""

from datetime import datetime
from typing import Optional
from uuid import uuid4

from notification_service.models import (
    NotificationLog,
    NotificationRequest,
    DeliveryChannel,
    DeliveryStatus,
    MessageType,
)


# ===========================================================================
# IN-MEMORY LOG STORE
# In production: replace with a database table (e.g. notifications_log).
# ===========================================================================

NOTIFICATION_LOGS: list[NotificationLog] = []


# ===========================================================================
# CORE FUNCTIONS
# ===========================================================================

def save_log(
    request:         NotificationRequest,
    notification_id: str,
    status:          DeliveryStatus,
    error_detail:    Optional[str] = None,
) -> NotificationLog:
    """
    Saves a notification delivery record to the log store.

    Design reference:
      "Saves basic logs of sent notifications"
      "Stores: Recipient, Message type, Timestamp, Delivered or failed status"

    Called after every delivery attempt — both successes and failures are logged
    so that administrators can audit the full notification history.

    Returns the saved NotificationLog.
    """
    log = NotificationLog(
        notification_id   = notification_id,
        recipient_id      = request.recipient_id,
        recipient_contact = request.recipient_contact,
        message_type      = request.message_type,
        message           = request.message,
        channel           = request.channel,
        status            = status,
        timestamp         = datetime.now(),
        trip_id           = request.trip_id,
        sender_service    = request.sender_service,
        error_detail      = error_detail,
    )
    NOTIFICATION_LOGS.append(log)
    return log


def get_logs_by_recipient(recipient_id: str) -> list[NotificationLog]:
    """
    Returns all notification logs for a specific recipient.
    Used by administrators to view a user's notification history.

    Design reference: "Used for reference by administrators and troubleshooting"
    """
    return [log for log in NOTIFICATION_LOGS if log.recipient_id == recipient_id]


def get_logs_by_trip(trip_id: str) -> list[NotificationLog]:
    """
    Returns all notification logs associated with a specific trip.
    Useful for tracing all communications sent during a trip lifecycle.
    """
    return [log for log in NOTIFICATION_LOGS if log.trip_id == trip_id]


def get_logs_by_status(status: DeliveryStatus) -> list[NotificationLog]:
    """
    Returns all logs filtered by delivery status (delivered or failed).
    Used for troubleshooting failed deliveries.

    Design reference: "Used for reference by administrators and troubleshooting"
    """
    return [log for log in NOTIFICATION_LOGS if log.status == status]


def get_all_logs(
    limit:  int = 100,
    offset: int = 0,
) -> list[NotificationLog]:
    """
    Returns paginated notification logs, most recent first.
    Used by administrators for full audit view.
    """
    sorted_logs = sorted(
        NOTIFICATION_LOGS,
        key=lambda log: log.timestamp,
        reverse=True,
    )
    return sorted_logs[offset: offset + limit]


def get_log_summary() -> dict:
    """
    Returns a summary of all notification logs.
    Useful for Fleet Manager / admin dashboards.
    """
    total     = len(NOTIFICATION_LOGS)
    delivered = sum(1 for log in NOTIFICATION_LOGS if log.status == DeliveryStatus.DELIVERED)
    failed    = sum(1 for log in NOTIFICATION_LOGS if log.status == DeliveryStatus.FAILED)

    by_channel = {}
    for log in NOTIFICATION_LOGS:
        channel = log.channel.value
        by_channel[channel] = by_channel.get(channel, 0) + 1

    by_type = {}
    for log in NOTIFICATION_LOGS:
        msg_type = log.message_type.value
        by_type[msg_type] = by_type.get(msg_type, 0) + 1

    return {
        "total":      total,
        "delivered":  delivered,
        "failed":     failed,
        "by_channel": by_channel,
        "by_type":    by_type,
    }