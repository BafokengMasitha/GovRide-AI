"""
tests/test_notification_service.py
------------------------------------
Tests for the Notification Service.

Design reference:
  "Notification Service — lightweight delivery layer:
   1. Receive a notification request from another microservice
   2. Validate the notification payload (recipient + message + channel)
   3. Deliver the message via the specified channel (SMS, email, in-app)
   4. Return a basic success/failure response
   5. Log the message delivery outcome for record-keeping"

Test structure:
  - TestIntakeHandler     — validation rules
  - TestDeliveryEngine    — channel routing and delivery
  - TestNotificationLogManager — log storage and retrieval
  - TestNotificationPipeline  — full end-to-end flow
"""

import pytest
from datetime import datetime

from notification_service.models import (
    NotificationRequest,
    DeliveryChannel,
    DeliveryStatus,
    MessageType,
)
from notification_service.engines.intake_handler import (
    handle_intake,
    validate_notification,
)
from notification_service.engines.delivery_engine import (
    deliver,
    get_in_app_notifications,
    mark_in_app_read,
    IN_APP_INBOX,
)
from notification_service.engines.notification_log_manager import (
    save_log,
    get_logs_by_recipient,
    get_logs_by_trip,
    get_logs_by_status,
    get_all_logs,
    get_log_summary,
    NOTIFICATION_LOGS,
)


# ===========================================================================
# FIXTURES
# ===========================================================================

@pytest.fixture(autouse=True)
def reset_state():
    """Clears all in-memory stores before each test."""
    IN_APP_INBOX.clear()
    NOTIFICATION_LOGS.clear()
    yield
    IN_APP_INBOX.clear()
    NOTIFICATION_LOGS.clear()


def make_sms_request(**kwargs) -> NotificationRequest:
    """Helper — creates a valid SMS notification request."""
    defaults = dict(
        recipient_id      = "D001",
        recipient_contact = "+26650001111",
        message_type      = MessageType.TRIP_ALLOCATED,
        message           = "Your trip TR-001 has been allocated. Vehicle: ABC-123.",
        channel           = DeliveryChannel.SMS,
        trip_id           = "TR-001",
        sender_service    = "fleet_management",
    )
    defaults.update(kwargs)
    return NotificationRequest(**defaults)


def make_email_request(**kwargs) -> NotificationRequest:
    """Helper — creates a valid Email notification request."""
    defaults = dict(
        recipient_id      = "U001",
        recipient_contact = "thabo.mohapi@gov.ls",
        message_type      = MessageType.TRIP_APPROVED,
        message           = "Your trip request TR-001 has been approved.",
        channel           = DeliveryChannel.EMAIL,
        trip_id           = "TR-001",
        sender_service    = "fleet_management",
    )
    defaults.update(kwargs)
    return NotificationRequest(**defaults)


def make_in_app_request(**kwargs) -> NotificationRequest:
    """Helper — creates a valid In-App notification request."""
    defaults = dict(
        recipient_id   = "U001",
        message_type   = MessageType.TOKEN_ISSUED,
        message        = "Your trip token is: 7F3K2P. Valid for 24 hours.",
        channel        = DeliveryChannel.IN_APP,
        trip_id        = "TR-001",
        sender_service = "fleet_management",
    )
    defaults.update(kwargs)
    return NotificationRequest(**defaults)


# ===========================================================================
# STAGE 1 — INTAKE HANDLER
# ===========================================================================

class TestIntakeHandler:

    # -----------------------------------------------------------------------
    # VALID REQUESTS
    # -----------------------------------------------------------------------

    def test_valid_sms_request_passes(self):
        """A well-formed SMS request should pass validation."""
        request = make_sms_request()
        result  = handle_intake(request)
        assert result["valid"] is True
        assert result["errors"] == []

    def test_valid_email_request_passes(self):
        """A well-formed email request should pass validation."""
        request = make_email_request()
        result  = handle_intake(request)
        assert result["valid"] is True
        assert result["errors"] == []

    def test_valid_in_app_request_passes(self):
        """A valid in-app request (no contact required) should pass."""
        request = make_in_app_request()
        result  = handle_intake(request)
        assert result["valid"] is True
        assert result["errors"] == []

    def test_in_app_requires_no_contact(self):
        """In-app notifications should not require recipient_contact."""
        request = make_in_app_request(recipient_contact=None)
        result  = handle_intake(request)
        assert result["valid"] is True

    # -----------------------------------------------------------------------
    # MISSING REQUIRED FIELDS
    # -----------------------------------------------------------------------

    def test_empty_recipient_id_fails(self):
        """Empty recipient_id should fail validation."""
        request = make_sms_request(recipient_id="")
        result  = handle_intake(request)
        assert result["valid"] is False
        assert any("Recipient ID" in e for e in result["errors"])

    def test_empty_message_fails(self):
        """Empty message content should fail validation."""
        request = make_sms_request(message="")
        result  = handle_intake(request)
        assert result["valid"] is False
        assert any("Message content" in e for e in result["errors"])

    def test_sms_without_contact_fails(self):
        """SMS notification without a phone number should fail."""
        request = make_sms_request(recipient_contact=None)
        result  = handle_intake(request)
        assert result["valid"] is False
        assert any("recipient_contact" in e for e in result["errors"])

    def test_email_without_contact_fails(self):
        """Email notification without an email address should fail."""
        request = make_email_request(recipient_contact=None)
        result  = handle_intake(request)
        assert result["valid"] is False
        assert any("recipient_contact" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # FORMAT VALIDATION
    # -----------------------------------------------------------------------

    def test_invalid_phone_number_fails(self):
        """A malformed phone number should fail SMS validation."""
        request = make_sms_request(recipient_contact="not-a-phone")
        result  = handle_intake(request)
        assert result["valid"] is False
        assert any("phone number" in e for e in result["errors"])

    def test_valid_lesotho_phone_passes(self):
        """A valid Lesotho phone number (+266XXXXXXXX) should pass."""
        request = make_sms_request(recipient_contact="+26650001111")
        result  = handle_intake(request)
        assert result["valid"] is True

    def test_invalid_email_fails(self):
        """A malformed email address should fail email validation."""
        request = make_email_request(recipient_contact="not-an-email")
        result  = handle_intake(request)
        assert result["valid"] is False
        assert any("email address" in e for e in result["errors"])

    def test_valid_email_passes(self):
        """A properly formatted email should pass validation."""
        request = make_email_request(recipient_contact="user@gov.ls")
        result  = handle_intake(request)
        assert result["valid"] is True

    def test_message_exceeding_max_length_fails(self):
        """Messages over 1000 characters should be rejected."""
        long_message = "x" * 1001
        request = make_sms_request(message=long_message)
        result  = handle_intake(request)
        assert result["valid"] is False
        assert any("maximum length" in e for e in result["errors"])

    def test_message_at_max_length_passes(self):
        """Messages of exactly 1000 characters should pass."""
        exact_message = "x" * 1000
        request = make_sms_request(message=exact_message)
        result  = handle_intake(request)
        assert result["valid"] is True

    # -----------------------------------------------------------------------
    # MULTIPLE ERRORS
    # -----------------------------------------------------------------------

    def test_multiple_validation_errors_returned(self):
        """All validation errors should be returned, not just the first."""
        request = make_sms_request(recipient_id="", message="")
        result  = handle_intake(request)
        assert result["valid"] is False
        assert len(result["errors"]) >= 2

    def test_validated_request_returned_on_success(self):
        """Valid intake should return the request object for downstream use."""
        request = make_sms_request()
        result  = handle_intake(request)
        assert result["request"] is not None
        assert result["request"].recipient_id == "D001"

    def test_request_is_none_on_failure(self):
        """Failed intake should return request=None."""
        request = make_sms_request(recipient_id="")
        result  = handle_intake(request)
        assert result["request"] is None


# ===========================================================================
# STAGE 2 — DELIVERY ENGINE
# ===========================================================================

class TestDeliveryEngine:

    # -----------------------------------------------------------------------
    # SMS DELIVERY
    # -----------------------------------------------------------------------

    def test_sms_delivery_returns_success(self):
        """SMS delivery stub should return success."""
        request = make_sms_request()
        result  = deliver(request)
        assert result["success"] is True
        assert result["status"] == DeliveryStatus.DELIVERED

    def test_sms_delivery_returns_notification_id(self):
        """Every delivery should return a unique notification ID."""
        request = make_sms_request()
        result  = deliver(request)
        assert result["notification_id"].startswith("NTF-")
        assert len(result["notification_id"]) == 12  # NTF- + 8 hex chars

    # -----------------------------------------------------------------------
    # EMAIL DELIVERY
    # -----------------------------------------------------------------------

    def test_email_delivery_returns_success(self):
        """Email delivery stub should return success."""
        request = make_email_request()
        result  = deliver(request)
        assert result["success"] is True
        assert result["status"] == DeliveryStatus.DELIVERED

    def test_email_delivery_returns_notification_id(self):
        """Email delivery should return a notification ID."""
        request = make_email_request()
        result  = deliver(request)
        assert result["notification_id"].startswith("NTF-")

    # -----------------------------------------------------------------------
    # IN-APP DELIVERY
    # -----------------------------------------------------------------------

    def test_in_app_delivery_returns_success(self):
        """In-app delivery should return success."""
        request = make_in_app_request()
        result  = deliver(request)
        assert result["success"] is True
        assert result["status"] == DeliveryStatus.DELIVERED

    def test_in_app_delivery_stores_in_inbox(self):
        """In-app delivery should store the notification in the user's inbox."""
        request = make_in_app_request(recipient_id="U001")
        deliver(request)
        inbox = get_in_app_notifications("U001")
        assert len(inbox) == 1
        assert inbox[0]["message"] == request.message

    def test_in_app_delivery_stores_correct_fields(self):
        """In-app notification should include all required fields."""
        request = make_in_app_request(recipient_id="U001", trip_id="TR-999")
        result  = deliver(request)
        inbox   = get_in_app_notifications("U001")
        item    = inbox[0]
        assert item["notification_id"] == result["notification_id"]
        assert item["message_type"]    == request.message_type.value
        assert item["trip_id"]         == "TR-999"
        assert item["is_read"]         is False
        assert "timestamp" in item

    def test_in_app_multiple_notifications_accumulate(self):
        """Multiple in-app deliveries to the same user should accumulate."""
        for i in range(3):
            deliver(make_in_app_request(
                recipient_id = "U001",
                message      = f"Notification {i}",
            ))
        inbox = get_in_app_notifications("U001")
        assert len(inbox) == 3

    def test_in_app_mark_as_read(self):
        """Marking a notification as read should set is_read=True."""
        request = make_in_app_request(recipient_id="U001")
        result  = deliver(request)
        ntf_id  = result["notification_id"]

        found = mark_in_app_read("U001", ntf_id)
        assert found is True

        inbox = get_in_app_notifications("U001")
        assert inbox[0]["is_read"] is True

    def test_mark_nonexistent_notification_returns_false(self):
        """Marking a non-existent notification as read should return False."""
        found = mark_in_app_read("U001", "NTF-DOESNOTEXIST")
        assert found is False

    def test_different_users_have_separate_inboxes(self):
        """Notifications to U001 should not appear in U002's inbox."""
        deliver(make_in_app_request(recipient_id="U001"))
        deliver(make_in_app_request(recipient_id="U002"))
        assert len(get_in_app_notifications("U001")) == 1
        assert len(get_in_app_notifications("U002")) == 1

    # -----------------------------------------------------------------------
    # NOTIFICATION ID UNIQUENESS
    # -----------------------------------------------------------------------

    def test_each_delivery_gets_unique_notification_id(self):
        """Every delivery attempt should produce a distinct notification ID."""
        ids = {deliver(make_sms_request())["notification_id"] for _ in range(10)}
        assert len(ids) == 10


# ===========================================================================
# STAGE 3 — NOTIFICATION LOG MANAGER
# ===========================================================================

class TestNotificationLogManager:

    def _deliver_and_log(self, request: NotificationRequest):
        """Helper — delivers and logs a notification, returns the log."""
        result = deliver(request)
        return save_log(
            request         = request,
            notification_id = result["notification_id"],
            status          = result["status"],
            error_detail    = result.get("error_detail"),
        )

    # -----------------------------------------------------------------------
    # LOG STORAGE
    # -----------------------------------------------------------------------

    def test_log_stores_all_required_fields(self):
        """Log must contain recipient, message type, timestamp, status."""
        request = make_sms_request(recipient_id="D001", trip_id="TR-001")
        log     = self._deliver_and_log(request)

        assert log.recipient_id   == "D001"
        assert log.message_type   == MessageType.TRIP_ALLOCATED
        assert log.status         == DeliveryStatus.DELIVERED
        assert log.trip_id        == "TR-001"
        assert log.channel        == DeliveryChannel.SMS
        assert isinstance(log.timestamp, datetime)

    def test_log_stored_in_notification_logs(self):
        """Saved log should appear in the NOTIFICATION_LOGS store."""
        self._deliver_and_log(make_sms_request())
        assert len(NOTIFICATION_LOGS) == 1

    def test_multiple_logs_accumulate(self):
        """Each delivery should add a new log entry."""
        for _ in range(5):
            self._deliver_and_log(make_sms_request())
        assert len(NOTIFICATION_LOGS) == 5

    # -----------------------------------------------------------------------
    # RETRIEVAL
    # -----------------------------------------------------------------------

    def test_get_logs_by_recipient(self):
        """Should return only logs for the specified recipient."""
        self._deliver_and_log(make_sms_request(recipient_id="D001"))
        self._deliver_and_log(make_sms_request(recipient_id="D002"))
        logs = get_logs_by_recipient("D001")
        assert len(logs) == 1
        assert logs[0].recipient_id == "D001"

    def test_get_logs_by_trip(self):
        """Should return only logs associated with the specified trip."""
        self._deliver_and_log(make_sms_request(trip_id="TR-001"))
        self._deliver_and_log(make_sms_request(trip_id="TR-002"))
        logs = get_logs_by_trip("TR-001")
        assert len(logs) == 1
        assert logs[0].trip_id == "TR-001"

    def test_get_logs_by_status_delivered(self):
        """get_logs_by_status should return only delivered logs."""
        self._deliver_and_log(make_sms_request())
        logs = get_logs_by_status(DeliveryStatus.DELIVERED)
        assert len(logs) == 1
        assert logs[0].status == DeliveryStatus.DELIVERED

    def test_get_all_logs_returns_all(self):
        """get_all_logs should return all stored logs."""
        for _ in range(3):
            self._deliver_and_log(make_sms_request())
        logs = get_all_logs()
        assert len(logs) == 3

    def test_get_all_logs_most_recent_first(self):
        """Logs should be returned most recent first."""
        self._deliver_and_log(make_sms_request(message="First"))
        self._deliver_and_log(make_sms_request(message="Second"))
        logs = get_all_logs()
        # Most recent should be "Second" (later timestamp)
        assert logs[0].timestamp >= logs[1].timestamp

    def test_get_logs_pagination(self):
        """get_all_logs should respect limit and offset."""
        for _ in range(10):
            self._deliver_and_log(make_sms_request())
        page1 = get_all_logs(limit=5, offset=0)
        page2 = get_all_logs(limit=5, offset=5)
        assert len(page1) == 5
        assert len(page2) == 5
        # No overlap
        ids1 = {log.notification_id for log in page1}
        ids2 = {log.notification_id for log in page2}
        assert ids1.isdisjoint(ids2)

    def test_empty_recipient_log_returns_empty_list(self):
        """Requesting logs for a recipient with none returns empty list."""
        logs = get_logs_by_recipient("U_NOBODY")
        assert logs == []

    # -----------------------------------------------------------------------
    # SUMMARY
    # -----------------------------------------------------------------------

    def test_summary_counts_correctly(self):
        """Log summary should accurately reflect totals by status and channel."""
        self._deliver_and_log(make_sms_request())
        self._deliver_and_log(make_email_request())
        self._deliver_and_log(make_in_app_request())

        summary = get_log_summary()
        assert summary["total"]     == 3
        assert summary["delivered"] == 3
        assert summary["failed"]    == 0
        assert summary["by_channel"]["sms"]    == 1
        assert summary["by_channel"]["email"]  == 1
        assert summary["by_channel"]["in_app"] == 1

    def test_summary_is_empty_when_no_logs(self):
        """Summary should show zeros when no logs exist."""
        summary = get_log_summary()
        assert summary["total"]     == 0
        assert summary["delivered"] == 0
        assert summary["failed"]    == 0


# ===========================================================================
# FULL PIPELINE TESTS
# ===========================================================================

class TestNotificationPipeline:
    """
    End-to-end tests that exercise the full design flow:
      intake -> valid? -> delivery -> log -> response
    """

    def _full_pipeline(self, request: NotificationRequest) -> dict:
        """Simulates what the API endpoint does."""
        intake = handle_intake(request)
        if not intake["valid"]:
            return {"success": False, "errors": intake["errors"]}

        delivery = deliver(request)
        log      = save_log(
            request         = request,
            notification_id = delivery["notification_id"],
            status          = delivery["status"],
        )
        return {
            "success":         delivery["success"],
            "notification_id": delivery["notification_id"],
            "status":          delivery["status"],
            "log":             log,
        }

    def test_full_sms_pipeline(self):
        """Full SMS pipeline should succeed end-to-end."""
        result = self._full_pipeline(make_sms_request())
        assert result["success"] is True
        assert result["status"]  == DeliveryStatus.DELIVERED
        assert len(NOTIFICATION_LOGS) == 1

    def test_full_email_pipeline(self):
        """Full email pipeline should succeed end-to-end."""
        result = self._full_pipeline(make_email_request())
        assert result["success"] is True
        assert len(NOTIFICATION_LOGS) == 1

    def test_full_in_app_pipeline(self):
        """Full in-app pipeline should succeed and populate inbox."""
        result = self._full_pipeline(make_in_app_request(recipient_id="U001"))
        assert result["success"] is True
        assert len(get_in_app_notifications("U001")) == 1
        assert len(NOTIFICATION_LOGS) == 1

    def test_invalid_request_stops_pipeline(self):
        """Invalid intake should stop pipeline — no delivery, no log."""
        result = self._full_pipeline(make_sms_request(recipient_id=""))
        assert result["success"] is False
        assert len(NOTIFICATION_LOGS) == 0
        assert len(IN_APP_INBOX) == 0

    def test_all_message_types_are_deliverable(self):
        """Every MessageType should produce a successful delivery."""
        for msg_type in MessageType:
            request = make_in_app_request(
                message_type = msg_type,
                message      = f"Test notification for {msg_type.value}",
            )
            intake = handle_intake(request)
            assert intake["valid"] is True, f"Intake failed for {msg_type.value}"
            result = deliver(request)
            assert result["success"] is True, f"Delivery failed for {msg_type.value}"

    def test_trip_lifecycle_notifications_all_logged(self):
        """
        Simulates a full trip lifecycle — every event generates a notification
        that is correctly logged with the trip_id for traceability.
        """
        trip_id = "TR-LIFECYCLE"

        events = [
            (MessageType.TRIP_APPROVED,   "U001",  DeliveryChannel.IN_APP, None),
            (MessageType.TRIP_ALLOCATED,  "D001",  DeliveryChannel.SMS,    "+26650001111"),
            (MessageType.TOKEN_ISSUED,    "U001",  DeliveryChannel.IN_APP, None),
            (MessageType.TRIP_STARTED,    "U001",  DeliveryChannel.IN_APP, None),
            (MessageType.TRIP_ARRIVED,    "U001",  DeliveryChannel.IN_APP, None),
            (MessageType.TRIP_COMPLETED,  "F001",  DeliveryChannel.IN_APP, None),
        ]

        for msg_type, recipient, channel, contact in events:
            request = NotificationRequest(
                recipient_id      = recipient,
                recipient_contact = contact,
                message_type      = msg_type,
                message           = f"Trip {trip_id}: {msg_type.value}",
                channel           = channel,
                trip_id           = trip_id,
                sender_service    = "fleet_management",
            )
            self._full_pipeline(request)

        trip_logs = get_logs_by_trip(trip_id)
        assert len(trip_logs) == len(events)
        assert all(log.trip_id == trip_id for log in trip_logs)