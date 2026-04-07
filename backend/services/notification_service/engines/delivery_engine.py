"""
notification_service/engines/delivery_engine.py
-------------------------------------------------
Responsible for:
  1. Routing validated notifications to the correct channel
  2. Sending via SMS gateway, Email provider, or In-App publisher
  3. Returning a simple success or failure result

Design reference:
  "Delivery Engine:
   - Sends the message through the requested channel:
       SMS gateway
       Email provider
       In-app notification publisher
   - Returns a simple success or failure result"

  Diagram: "Which Channel?" decision routes to:
    SMS   -> Send via SMS Gateway
    Email -> Send via Email Provider
    In-App -> Publish to In-App Notification System

Channel stubs:
  In a production deployment these would integrate with real providers:
    SMS   -> Africa's Talking (covers Lesotho, free sandbox tier)
             https://africastalking.com — supports +266 (Lesotho) numbers
    Email -> SendGrid or SMTP relay
    In-App -> WebSocket push or polling store (our in-memory store for now)

  For GovRide's development phase all three channels are stubbed —
  they log what would be sent and return success. Swapping in real
  providers requires only replacing the three _send_* functions below.
"""

import logging
from datetime import datetime
from uuid import uuid4

from notification_service.models import (
    NotificationRequest,
    NotificationResponse,
    DeliveryChannel,
    DeliveryStatus,
)

logger = logging.getLogger(__name__)


# ===========================================================================
# IN-APP NOTIFICATION STORE
# In production: replace with a WebSocket push service or a DB table
# that the frontend polls. For now: in-memory per-user inbox.
# ===========================================================================

# user_id -> list of in-app notifications
IN_APP_INBOX: dict[str, list[dict]] = {}


def get_in_app_notifications(recipient_id: str) -> list[dict]:
    """Returns all in-app notifications for a user. Used by the API layer."""
    return IN_APP_INBOX.get(recipient_id, [])


def mark_in_app_read(recipient_id: str, notification_id: str) -> bool:
    """Marks a specific in-app notification as read. Returns True if found."""
    notifications = IN_APP_INBOX.get(recipient_id, [])
    for n in notifications:
        if n["notification_id"] == notification_id:
            n["is_read"] = True
            return True
    return False


# ===========================================================================
# CHANNEL HANDLERS
# ===========================================================================

def _send_sms(request: NotificationRequest, notification_id: str) -> dict:
    """
    Sends a notification via SMS gateway.

    Design reference: "Send via SMS Gateway"

    Production: Africa's Talking API (covers Lesotho +266 numbers)
    Development: Stub — logs the message and returns success.

    Africa's Talking covers Lesotho and is the standard SMS gateway
    for Southern African government and NGO applications. Free sandbox
    available for development with no credit card required.

    Returns dict with success (bool) and error_detail (str | None).
    """
    phone = request.recipient_contact
    message = request.message

    # [STUB] In production: POST to Africa's Talking /messaging endpoint
    # import africastalking
    # africastalking.initialize(username, api_key)
    # sms = africastalking.SMS
    # response = sms.send(message, [phone])

    logger.info(
        f"[SMS] To: {phone} | "
        f"Recipient: {request.recipient_id} | "
        f"Type: {request.message_type.value} | "
        f"ID: {notification_id} | "
        f"Message: {message[:80]}{'...' if len(message) > 80 else ''}"
    )

    return {"success": True, "error_detail": None}


def _send_email(request: NotificationRequest, notification_id: str) -> dict:
    """
    Sends a notification via Email provider.

    Design reference: "Send via Email Provider"

    Production: SendGrid or government SMTP relay
    Development: Stub — logs the message and returns success.

    Returns dict with success (bool) and error_detail (str | None).
    """
    email = request.recipient_contact
    message = request.message

    # [STUB] In production: use SendGrid or smtplib
    # import sendgrid
    # sg = sendgrid.SendGridAPIClient(api_key)
    # mail = Mail(from_email, email, subject, message)
    # sg.send(mail)

    logger.info(
        f"[Email] To: {email} | "
        f"Recipient: {request.recipient_id} | "
        f"Type: {request.message_type.value} | "
        f"ID: {notification_id} | "
        f"Message: {message[:80]}{'...' if len(message) > 80 else ''}"
    )

    return {"success": True, "error_detail": None}


def _send_in_app(request: NotificationRequest, notification_id: str) -> dict:
    """
    Publishes a notification to the In-App Notification System.

    Design reference: "Publish to In-App Notification System"

    Production: WebSocket push or server-sent events to the React frontend.
    Development: Stores in IN_APP_INBOX dict, polled by GET /notifications/{id}.

    The frontend already auto-refreshes every 10 seconds — the in-app inbox
    will be visible on the next poll without any WebSocket infrastructure needed
    for the current development phase.

    Returns dict with success (bool) and error_detail (str | None).
    """
    recipient_id = request.recipient_id

    notification = {
        "notification_id": notification_id,
        "message_type":    request.message_type.value,
        "message":         request.message,
        "trip_id":         request.trip_id,
        "sender_service":  request.sender_service,
        "timestamp":       datetime.now().isoformat(),
        "is_read":         False,
    }

    if recipient_id not in IN_APP_INBOX:
        IN_APP_INBOX[recipient_id] = []

    IN_APP_INBOX[recipient_id].append(notification)

    logger.info(
        f"[In-App] Recipient: {recipient_id} | "
        f"Type: {request.message_type.value} | "
        f"ID: {notification_id} | "
        f"Inbox size: {len(IN_APP_INBOX[recipient_id])}"
    )

    return {"success": True, "error_detail": None}


# ===========================================================================
# CHANNEL ROUTER
# ===========================================================================

# Maps each DeliveryChannel to its handler function
_CHANNEL_HANDLERS = {
    DeliveryChannel.SMS:    _send_sms,
    DeliveryChannel.EMAIL:  _send_email,
    DeliveryChannel.IN_APP: _send_in_app,
}


def deliver(request: NotificationRequest) -> dict:
    """
    Routes a validated notification to the correct channel handler.

    Design reference:
      "Sends the message through the requested channel"
      "Returns a simple success or failure result"
      "Which Channel?" decision node in diagram

    Steps:
      1. Generate a unique notification ID
      2. Route to the correct channel handler
      3. Return success or failure result for the Log Manager

    Returns a dict with:
      - success (bool)
      - notification_id (str)
      - status (DeliveryStatus)
      - error_detail (str | None)
    """
    notification_id = f"NTF-{uuid4().hex[:8].upper()}"

    handler = _CHANNEL_HANDLERS.get(request.channel)

    if not handler:
        return {
            "success":         False,
            "notification_id": notification_id,
            "status":          DeliveryStatus.FAILED,
            "error_detail":    f"No handler registered for channel '{request.channel}'.",
        }

    try:
        result = handler(request, notification_id)
        return {
            "success":         result["success"],
            "notification_id": notification_id,
            "status":          DeliveryStatus.DELIVERED if result["success"] else DeliveryStatus.FAILED,
            "error_detail":    result.get("error_detail"),
        }

    except Exception as e:
        logger.error(
            f"[Delivery] Channel {request.channel.value} failed for "
            f"recipient {request.recipient_id}: {e}"
        )
        return {
            "success":         False,
            "notification_id": notification_id,
            "status":          DeliveryStatus.FAILED,
            "error_detail":    str(e),
        }