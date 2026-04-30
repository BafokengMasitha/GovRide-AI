"""
fleet_management/engines/notification_helper.py
------------------------------------------------
Thin wrapper around the Notification Service for use by fleet management engines.

Design note:
  All fleet management engines call notify() to send in-app notifications.
  In development: channel is always IN_APP (stored in memory, polled by frontend).
  In production: change DEFAULT_CHANNEL to SMS or EMAIL, or pass channel explicitly.

  This helper follows the same pattern as the rest of the fleet management engines:
  it returns silently on failure so a notification error never breaks a trip lifecycle event.
"""

import logging
from typing import Optional

logger = logging.getLogger(__name__)

# In development we use IN_APP for everything.
# In production: change to DeliveryChannel.SMS or DeliveryChannel.EMAIL
# or pass channel= explicitly per call.
_DEFAULT_CHANNEL = "in_app"


def notify(
    recipient_id: str,
    message_type: str,
    message: str,
    trip_id: Optional[str] = None,
    channel: str = _DEFAULT_CHANNEL,
) -> None:
    """
    Sends an in-app notification to a recipient.

    Called by fleet management engines at each lifecycle event.
    Failures are logged but never raised — a notification error must
    never interrupt a trip lifecycle operation.

    Args:
        recipient_id:  User ID, driver ID, or admin ID to receive the notification
        message_type:  One of the MessageType enum values (e.g. "trip_approved")
        message:       Human-readable notification text
        trip_id:       Optional trip reference for inbox grouping
        channel:       Delivery channel — "in_app" in development

    Production note:
        To add SMS/email, either change _DEFAULT_CHANNEL above or pass
        channel="sms" / channel="email" and ensure recipient_contact
        is available. The notification service delivery_engine.py
        _send_sms() and _send_email() stubs are the only files to update.
    """
    try:
        from notification_service.models import (
            NotificationRequest,
            DeliveryChannel,
            MessageType,
        )
        from notification_service.engines.intake_handler import handle_intake
        from notification_service.engines.delivery_engine import deliver
        from notification_service.engines.notification_log_manager import save_log

        request = NotificationRequest(
            recipient_id      = recipient_id,
            recipient_contact = None,
            message_type      = MessageType(message_type),
            message           = message,
            channel           = DeliveryChannel(channel),
            trip_id           = trip_id,
            sender_service    = "fleet_management",
        )

        intake = handle_intake(request)
        if not intake["valid"]:
            logger.warning(f"[Notify] Invalid request for {recipient_id}: {intake['errors']}")
            return

        result = deliver(request)
        save_log(
            request         = request,
            notification_id = result["notification_id"],
            status          = result["status"],
            error_detail    = result.get("error_detail"),
        )

        logger.info(
            f"[Notify] {message_type} → {recipient_id} "
            f"via {channel} | trip={trip_id} | status={result['status'].value}"
        )

    except Exception as e:
        # Never let a notification failure break a lifecycle operation
        logger.error(f"[Notify] Failed to send {message_type} to {recipient_id}: {e}")