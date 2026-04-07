"""
notification_service/api/notification_api.py
---------------------------------------------
FastAPI router for the Notification Service.

Design reference:
  "The Notification Service acts as a simple delivery layer that sends
   outgoing notifications on behalf of other microservices."

  Full flow per design diagram:
    POST /notify
      -> Notification Intake Handler (validate)
      -> Is Valid? No  -> return 400 Invalid Notification Response
      -> Is Valid? Yes -> Delivery Engine (which channel?)
                      -> SMS / Email / In-App
                      -> Notification Log Manager (save record)
                      -> Return success/failure to calling microservice

Endpoints:
  POST /notifications/notify             -- send a notification (called by other services)
  GET  /notifications/logs               -- all logs (admin/troubleshoot)
  GET  /notifications/logs/{recipient_id} -- logs for a specific recipient
  GET  /notifications/logs/trip/{trip_id} -- logs for a specific trip
  GET  /notifications/inbox/{user_id}    -- in-app inbox for a user
  PATCH /notifications/inbox/{user_id}/{notification_id}/read -- mark as read
  GET  /notifications/summary            -- delivery summary stats
  GET  /notifications/health             -- health check
"""

from fastapi import APIRouter, HTTPException, Query, status

from notification_service.models import (
    NotificationRequest,
    NotificationResponse,
    DeliveryStatus,
)
from notification_service.engines.intake_handler import handle_intake
from notification_service.engines.delivery_engine import (
    deliver,
    get_in_app_notifications,
    mark_in_app_read,
)
from notification_service.engines.notification_log_manager import (
    save_log,
    get_logs_by_recipient,
    get_logs_by_trip,
    get_logs_by_status,
    get_all_logs,
    get_log_summary,
)


router = APIRouter(prefix="/notifications", tags=["Notification Service"])


# ===========================================================================
# MAIN DELIVERY ENDPOINT
# ===========================================================================

@router.post(
    "/notify",
    response_model=NotificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Send a notification",
    description=(
        "Called by other microservices to send a notification. "
        "Validates the payload, routes to the correct channel "
        "(SMS, Email, In-App), logs the result, and returns "
        "a success or failure response."
    ),
)
def send_notification(request: NotificationRequest):
    """
    Full notification pipeline per design diagram:
      1. Intake Handler validates the request
      2. Delivery Engine routes to correct channel
      3. Log Manager saves the outcome
      4. Response returned to calling microservice
    """
    # Step 1 — Intake Handler: validate
    intake_result = handle_intake(request)

    if not intake_result["valid"]:
        # Design reference: "Return Invalid Notification Response" (red circle in diagram)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error":  "Invalid notification request.",
                "errors": intake_result["errors"],
            },
        )

    # Step 2 — Delivery Engine: route and send
    delivery_result = deliver(request)

    # Step 3 — Log Manager: save the outcome
    log = save_log(
        request         = request,
        notification_id = delivery_result["notification_id"],
        status          = delivery_result["status"],
        error_detail    = delivery_result.get("error_detail"),
    )

    # Step 4 — Return response to calling microservice
    # Design reference: "Output to Original Microservice" (diagram)
    return NotificationResponse(
        success         = delivery_result["success"],
        notification_id = delivery_result["notification_id"],
        recipient_id    = request.recipient_id,
        channel         = request.channel,
        status          = delivery_result["status"],
        message         = (
            f"Notification {delivery_result['status'].value} via {request.channel.value}."
            if delivery_result["success"]
            else f"Notification failed: {delivery_result.get('error_detail', 'Unknown error')}"
        ),
        errors = [delivery_result["error_detail"]] if delivery_result.get("error_detail") else [],
    )


# ===========================================================================
# IN-APP INBOX ENDPOINTS
# ===========================================================================

@router.get(
    "/inbox/{user_id}",
    status_code=status.HTTP_200_OK,
    summary="Get in-app notification inbox for a user",
    description=(
        "Returns all in-app notifications for a user, most recent first. "
        "The React frontend polls this endpoint every 10 seconds. "
        "Unread notifications are flagged with is_read: false."
    ),
)
def get_inbox(user_id: str):
    notifications = get_in_app_notifications(user_id)
    unread = sum(1 for n in notifications if not n.get("is_read", False))
    return {
        "user_id":       user_id,
        "total":         len(notifications),
        "unread":        unread,
        "notifications": sorted(
            notifications,
            key=lambda n: n["timestamp"],
            reverse=True,
        ),
    }


@router.patch(
    "/inbox/{user_id}/{notification_id}/read",
    status_code=status.HTTP_200_OK,
    summary="Mark an in-app notification as read",
)
def mark_read(user_id: str, notification_id: str):
    found = mark_in_app_read(user_id, notification_id)
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Notification '{notification_id}' not found for user '{user_id}'.",
        )
    return {"success": True, "notification_id": notification_id, "is_read": True}


# ===========================================================================
# LOG ENDPOINTS (admin / troubleshooting)
# ===========================================================================

@router.get(
    "/logs",
    status_code=status.HTTP_200_OK,
    summary="Get all notification logs",
    description=(
        "Returns paginated notification logs, most recent first. "
        "Used by administrators for full audit view. "
        "Design reference: 'Used for reference by administrators and troubleshooting'"
    ),
)
def list_logs(
    limit:  int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0,   ge=0),
    status_filter: str = Query(default=None, description="Filter by 'delivered' or 'failed'"),
):
    if status_filter:
        try:
            filter_status = DeliveryStatus(status_filter)
            logs = get_logs_by_status(filter_status)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status filter '{status_filter}'. Use 'delivered' or 'failed'.",
            )
    else:
        logs = get_all_logs(limit=limit, offset=offset)

    return {
        "total": len(logs),
        "logs":  [log.model_dump() for log in logs],
    }


@router.get(
    "/logs/recipient/{recipient_id}",
    status_code=status.HTTP_200_OK,
    summary="Get notification logs for a specific recipient",
    description="Returns all notification logs for a user. Used for troubleshooting.",
)
def logs_for_recipient(recipient_id: str):
    logs = get_logs_by_recipient(recipient_id)
    return {
        "recipient_id": recipient_id,
        "total":        len(logs),
        "logs":         [log.model_dump() for log in logs],
    }


@router.get(
    "/logs/trip/{trip_id}",
    status_code=status.HTTP_200_OK,
    summary="Get all notification logs for a trip",
    description="Returns every notification sent during a trip's lifecycle.",
)
def logs_for_trip(trip_id: str):
    logs = get_logs_by_trip(trip_id)
    return {
        "trip_id": trip_id,
        "total":   len(logs),
        "logs":    [log.model_dump() for log in logs],
    }


# ===========================================================================
# SUMMARY AND HEALTH
# ===========================================================================

@router.get(
    "/summary",
    status_code=status.HTTP_200_OK,
    summary="Get notification delivery summary",
    description="Returns total counts by status, channel, and message type.",
)
def notification_summary():
    return get_log_summary()


@router.get(
    "/health",
    status_code=status.HTTP_200_OK,
    summary="Notification service health check",
)
def health():
    return {
        "service":  "GovRide Notification Service",
        "status":   "healthy",
        "channels": ["sms", "email", "in_app"],
        "note":     "SMS and Email channels are stubbed — replace with real providers for production.",
    }