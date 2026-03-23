"""
tests/test_fleet_management.py
-------------------------------
Tests for the Fleet Management Service — covering everything built so far.

Flow being tested:
  1. Employee submits a trip request         (trip_request_processor)
  2. Admin Manager approves or rejects       (heuristic_allocation_engine - Stage 1)
  3. System auto-allocates vehicle & driver  (heuristic_allocation_engine - Stage 2)
  4. Fleet Manager override (optional)       (heuristic_allocation_engine - Stage 3)
  5. Token issued & consumed                 (token_generator_engine)
  6. Trip lifecycle — start, GPS, arrive, complete (trip_lifecycle_engine)
  7. Driver & vehicle state management            (driver_vehicle_state_manager)

Run from backend/:
  pytest tests/test_fleet_management.py -v
"""

import pytest
from datetime import datetime, timedelta

from fleet_management.models import (
    TripStatus,
    VehicleStatus,
    DriverStatus,
    TripRequestIn,
    AdminApprovalIn,
    AllocationIn,
)
from fleet_management.engines.trip_request_processor import (
    TRIP_REQUESTS,
    EMPLOYEES,
    create_trip_request,
    get_trip,
    get_trips_by_status,
)
from fleet_management.engines.heuristic_allocation_engine import (
    VEHICLE_POOL,
    DRIVER_POOL,
    ADMIN_MANAGERS,
    FLEET_MANAGERS,
    process_admin_decision,
    fleet_manager_override,
)
from fleet_management.models import TokenMode, TokenRequestIn, TripStatus
from fleet_management.engines.token_generator_engine import (
    TOKENS,
    issue_token,
    get_token_for_employee,
    consume_token,
)
from fleet_management.engines.trip_lifecycle_engine import (
    start_trip,
    update_gps,
    driver_mark_arrived,
    employee_confirm_completion,
    get_trip_status,
)
from fleet_management.engines.driver_vehicle_state_manager import (
    compute_vehicle_readiness,
    refresh_all_vehicle_readiness,
    update_vehicle_odometer,
    record_vehicle_service,
    update_driver_hours,
    reset_driver_hours_manually,
    get_fleet_availability_snapshot,
    MAX_DRIVER_HOURS_BIWEEKLY,
    SERVICE_INTERVAL_KM,
)


# ===========================================================================
# FIXTURES
# ===========================================================================

@pytest.fixture(autouse=True)
def reset_state():
    """
    Resets all in-memory stores before each test.
    This ensures tests are fully isolated — one test's data
    does not bleed into the next.
    """
    TRIP_REQUESTS.clear()
    TOKENS.clear()

    for v in VEHICLE_POOL:
        v.current_status = VehicleStatus.AVAILABLE
        v.readiness_score = 0.9
        v.odometer_km = 1000.0
        v.last_service_odometer_km = 0.0
        v.manufacture_date = datetime.now() - timedelta(days=365 * 3)  # 3 years old
        v.last_service_date = datetime.now() - timedelta(days=30)       # Serviced 30 days ago

    for d in DRIVER_POOL:
        d.status = DriverStatus.AVAILABLE
        d.hours_driven_this_period = 0.0
        d.hours_period_start = datetime.now()
        d.current_vehicle_id = None

    yield  # test runs here


def make_trip_request(
    user_id: str = "U001",
    pickup_location: str = "Maseru Central",
    destination: str = "Thaba-Tseka District Hospital",
    trip_date: datetime | None = None,
    purpose: str = "Medical supply delivery",
    passengers: int = 2,
) -> TripRequestIn:
    """Helper to build a valid TripRequestIn with sensible defaults."""
    return TripRequestIn(
        user_id=user_id,
        pickup_location=pickup_location,
        destination=destination,
        trip_date=trip_date or datetime.now() + timedelta(days=1),
        purpose=purpose,
        passengers=passengers,
    )


# ===========================================================================
# STAGE 1 — TRIP REQUEST CREATION
# ===========================================================================

class TestTripRequestCreation:

    def test_valid_trip_request_is_created(self):
        """A valid request from a known employee should succeed."""
        result = create_trip_request(make_trip_request())

        assert result["success"] is True
        assert result["trip"] is not None
        assert result["trip"].status == TripStatus.PENDING
        assert len(TRIP_REQUESTS) == 1

    def test_trip_gets_unique_request_id(self):
        """Every trip must have a unique request ID."""
        result1 = create_trip_request(make_trip_request())
        result2 = create_trip_request(make_trip_request())

        assert result1["trip"].request_id != result2["trip"].request_id

    def test_unknown_employee_is_rejected(self):
        """A user ID that does not exist should fail with a clear error."""
        result = create_trip_request(make_trip_request(user_id="U999"))

        assert result["success"] is False
        assert any("not found" in e for e in result["errors"])

    def test_past_trip_date_is_rejected(self):
        """A trip date in the past should fail validation."""
        result = create_trip_request(
            make_trip_request(trip_date=datetime.now() - timedelta(days=1))
        )

        assert result["success"] is False
        assert any("past" in e for e in result["errors"])

    def test_same_pickup_and_destination_rejected(self):
        """Pickup and destination cannot be the same place."""
        result = create_trip_request(
            make_trip_request(pickup_location="Maseru Central", destination="Maseru Central")
        )

        assert result["success"] is False
        assert any("same" in e for e in result["errors"])

    def test_empty_destination_rejected(self):
        """Empty destination should fail validation."""
        result = create_trip_request(make_trip_request(destination="   "))

        assert result["success"] is False
        assert any("Destination" in e for e in result["errors"])

    def test_zero_passengers_rejected(self):
        """Passenger count must be at least 1."""
        result = create_trip_request(make_trip_request(passengers=0))

        assert result["success"] is False
        assert any("Passenger" in e for e in result["errors"])


# ===========================================================================
# STAGE 2 — ADMIN APPROVAL
# ===========================================================================

class TestAdminApproval:

    def test_admin_approves_trip_and_system_allocates(self):
        """
        Approving a trip should immediately trigger auto-allocation.
        Trip should end up ALLOCATED with a vehicle and driver assigned.
        """
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        result = process_admin_decision(
            request_id,
            admin_id="A001",
            data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is True
        assert result["status"] == TripStatus.ALLOCATED
        assert result["vehicle"] is not None
        assert result["driver"] is not None

    def test_admin_rejects_trip(self):
        """Rejecting a trip should set status to REJECTED with a reason."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        result = process_admin_decision(
            request_id,
            admin_id="A001",
            data=AdminApprovalIn(approve=False, rejection_reason="Budget freeze.")
        )

        assert result["success"] is True
        assert result["status"] == TripStatus.REJECTED
        assert result["reason"] == "Budget freeze."

    def test_wrong_ministry_admin_cannot_approve(self):
        """
        Admin Manager from M002 should not be able to approve
        a trip from an employee in M001.
        """
        trip_result = create_trip_request(make_trip_request(user_id="U001"))  # M001 employee
        request_id = trip_result["trip"].request_id

        result = process_admin_decision(
            request_id,
            admin_id="A002",  # M002 admin
            data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is False
        assert any("authorised" in e for e in result["errors"])

    def test_cannot_approve_non_pending_trip(self):
        """Admin cannot approve a trip that is already approved or rejected."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        # Approve once
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        # Try to approve again
        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is False
        assert any("not pending" in e for e in result["errors"])

    def test_approving_nonexistent_trip_fails(self):
        """Trying to approve a trip ID that does not exist should fail cleanly."""
        result = process_admin_decision(
            "TR-DOESNOTEXIST",
            admin_id="A001",
            data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is False
        assert any("not found" in e for e in result["errors"])


# ===========================================================================
# STAGE 3 — AUTONOMOUS ALLOCATION
# ===========================================================================

class TestAutoAllocation:

    def test_vehicle_and_driver_are_locked_after_allocation(self):
        """
        After allocation, the assigned vehicle should be ON_TRIP
        and the assigned driver should be ON_TRIP.
        """
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        vehicle = next(v for v in VEHICLE_POOL if v.vehicle_id == trip.assigned_vehicle_id)
        driver = next(d for d in DRIVER_POOL if d.driver_id == trip.assigned_driver_id)

        assert vehicle.current_status == VehicleStatus.ON_TRIP
        assert driver.status == DriverStatus.ON_TRIP

    def test_no_vehicle_available_escalates_to_standby(self):
        """
        When all vehicles are unavailable, the system should flag
        escalation to the Standby Market Engine.
        """
        for v in VEHICLE_POOL:
            v.current_status = VehicleStatus.MAINTENANCE

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is False
        assert result["escalate_to_standby"] is True

    def test_no_driver_available_blocks_trip(self):
        """
        When all drivers are unavailable, the trip should stay
        APPROVED and not be allocated.
        """
        for d in DRIVER_POOL:
            d.status = DriverStatus.ON_TRIP

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is False
        assert result["escalate_to_standby"] is False

        # Trip should still be APPROVED — not ALLOCATED
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.APPROVED

    def test_most_rested_driver_is_selected(self):
        """
        The driver with the fewest hours_driven_this_period should
        always be selected over a more fatigued one.
        """
        DRIVER_POOL[0].hours_driven_this_period = 7.0          # D001 — tired
        DRIVER_POOL[1].hours_driven_this_period = 1.0          # D002 — rested
        DRIVER_POOL[2].status = DriverStatus.ON_TRIP     # D003 — not available

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.assigned_driver_id == "D002"  # Rested driver should be picked

    def test_highest_readiness_vehicle_is_selected(self):
        """
        Among vehicles that qualify, the one with the highest
        readiness_score should be selected.
        """
        VEHICLE_POOL[0].readiness_score = 0.5   # V001 — lower
        VEHICLE_POOL[1].readiness_score = 0.99  # V002 — higher

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.assigned_vehicle_id == "V002"


# ===========================================================================
# STAGE 4 — FLEET MANAGER OVERRIDE (OPTIONAL)
# ===========================================================================

class TestFleetManagerOverride:

    def _get_allocated_trip_id(self) -> str:
        """Helper — creates and approves a trip, returns its request_id."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )
        return request_id

    def test_fleet_manager_can_override_vehicle(self):
        """Fleet Manager should be able to swap the vehicle on an allocated trip."""
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        # Pick a vehicle that is not currently assigned
        new_vehicle = next(
            v for v in VEHICLE_POOL
            if v.vehicle_id != trip.assigned_vehicle_id
            and v.current_status == VehicleStatus.AVAILABLE
        )

        result = fleet_manager_override(
            request_id,
            data=AllocationIn(fleet_manager_id="F001", vehicle_id=new_vehicle.vehicle_id)
        )

        assert result["success"] is True
        assert result["vehicle"]["vehicle_id"] == new_vehicle.vehicle_id

    def test_previous_vehicle_is_released_on_override(self):
        """
        When the Fleet Manager overrides, the previously allocated
        vehicle must be released back to AVAILABLE.
        """
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None
        prev_vehicle_id = trip.assigned_vehicle_id

        new_vehicle = next(
            v for v in VEHICLE_POOL
            if v.vehicle_id != prev_vehicle_id
            and v.current_status == VehicleStatus.AVAILABLE
        )

        fleet_manager_override(
            request_id,
            data=AllocationIn(fleet_manager_id="F001", vehicle_id=new_vehicle.vehicle_id)
        )

        prev_vehicle = next(v for v in VEHICLE_POOL if v.vehicle_id == prev_vehicle_id)
        assert prev_vehicle.current_status == VehicleStatus.AVAILABLE

    def test_cannot_override_pending_trip(self):
        """Fleet Manager cannot override a trip that hasn't been allocated yet."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id  # Still PENDING

        result = fleet_manager_override(
            request_id,
            data=AllocationIn(fleet_manager_id="F001")
        )

        assert result["success"] is False
        assert any("ALLOCATED" in e for e in result["errors"])

    def test_unknown_fleet_manager_is_rejected(self):
        """An unrecognised fleet manager ID should fail."""
        request_id = self._get_allocated_trip_id()

        result = fleet_manager_override(
            request_id,
            data=AllocationIn(fleet_manager_id="F999")
        )

        assert result["success"] is False
        assert any("not found" in e for e in result["errors"])

    def test_unavailable_vehicle_cannot_be_assigned(self):
        """Fleet Manager cannot assign a vehicle that is already on a trip."""
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)

        # Try to assign the already-locked vehicle
        trip = get_trip(request_id)
        assert trip is not None
        result = fleet_manager_override(
            request_id,
            data=AllocationIn(
                fleet_manager_id="F001",
                vehicle_id=trip.assigned_vehicle_id  # Already ON_TRIP
            )
        )

        assert result["success"] is False
        assert any("not available" in e for e in result["errors"])


# ===========================================================================
# STAGE 5 — TOKEN GENERATION & CONSUMPTION
# ===========================================================================

class TestTokenEngine:

    def _get_allocated_trip_id(self) -> str:
        """Helper — creates and approves a trip, returns its request_id."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )
        return request_id

    def test_token_is_issued_automatically_on_allocation(self):
        """
        After admin approval triggers auto-allocation, a token should
        already exist for the trip — no manual token request needed.
        """
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        # token_id should be written onto the trip by the allocation engine
        assert trip.token_id is not None

        # The token should exist in the TOKENS store
        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None
        assert token.trip_id == request_id
        assert not token.is_used

    def test_token_expires_at_midnight_on_trip_date(self):
        """
        Token expiry should be set to 23:59:59 on the trip date —
        not a fixed number of hours from now.
        """
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None

        # Expiry should be on the same date as the trip
        assert token.expires_at.date() == trip.trip_date.date()
        assert token.expires_at.hour == 23
        assert token.expires_at.minute == 59
        assert token.expires_at.second == 59

    def test_employee_can_get_token_in_text_mode(self):
        """Employee should receive the raw token string when choosing text mode."""
        request_id = self._get_allocated_trip_id()

        result = get_token_for_employee(
            TokenRequestIn(trip_id=request_id, mode=TokenMode.TEXT)
        )

        assert result["success"] is True
        assert result["mode"] == TokenMode.TEXT
        assert result["token_value"] is not None
        assert result["qr_code_base64"] is None

    def test_employee_can_get_token_in_qr_mode(self):
        """
        Employee should receive a base64 QR image when choosing QR mode.
        This test is skipped if the qrcode library is not installed.
        """
        try:
            import qrcode  # noqa: F401
        except ImportError:
            pytest.skip("qrcode library not installed")

        request_id = self._get_allocated_trip_id()

        result = get_token_for_employee(
            TokenRequestIn(trip_id=request_id, mode=TokenMode.QR)
        )

        assert result["success"] is True
        assert result["mode"] == TokenMode.QR
        assert result["qr_code_base64"] is not None
        assert result["token_value"] is None

    def test_driver_can_consume_valid_token(self):
        """Driver should be able to authenticate with a valid token."""
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        # Get the raw token value
        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None

        result = consume_token(request_id, token.token_value)

        assert result["success"] is True
        assert token.is_used is True

    def test_token_cannot_be_consumed_twice(self):
        """Once a token is used, it cannot be used again."""
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None

        # First consumption — should succeed
        consume_token(request_id, token.token_value)

        # Second consumption — should fail
        result = consume_token(request_id, token.token_value)
        assert result["success"] is False
        assert any("already been used" in e for e in result["errors"])

    def test_wrong_token_value_is_rejected(self):
        """Driver entering the wrong token value should be rejected."""
        request_id = self._get_allocated_trip_id()

        result = consume_token(request_id, "WRONG-TOKEN")

        assert result["success"] is False
        assert any("Invalid token" in e for e in result["errors"])

    def test_expired_token_is_rejected_on_consume(self):
        """
        If the token has expired by the time the driver tries to use it,
        authentication should fail with a clear expiry message.
        """
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        # Manually expire the token by backdating its expiry
        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None
        token.expires_at = datetime.now() - timedelta(hours=1)

        result = consume_token(request_id, token.token_value)

        assert result["success"] is False
        assert any("expired" in e for e in result["errors"])

    def test_employee_gets_fresh_token_if_expired(self):
        """
        If the token has expired, the employee requesting a new one
        should automatically get a fresh token — no Fleet Manager needed.
        """
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        # Expire the current token
        old_token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert old_token is not None
        old_token.expires_at = datetime.now() - timedelta(hours=1)
        old_value = old_token.token_value

        # Employee requests their token — should get a fresh one
        result = get_token_for_employee(
            TokenRequestIn(trip_id=request_id, mode=TokenMode.TEXT)
        )

        assert result["success"] is True
        # New token value should be different from the expired one
        assert result["token_value"] != old_value

    def test_cannot_issue_token_for_non_allocated_trip(self):
        """Token cannot be issued for a trip that is still PENDING."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id  # Still PENDING

        result = issue_token(request_id)

        assert result["success"] is False
        assert any("not allocated" in e for e in result["errors"])

    def test_fleet_manager_override_issues_fresh_token(self):
        """
        When a Fleet Manager overrides an allocation, a new token
        should be issued — the old one should be invalidated.
        """
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        old_token_id = trip.token_id

        # Find an available vehicle to override with
        new_vehicle = next(
            v for v in VEHICLE_POOL
            if v.vehicle_id != trip.assigned_vehicle_id
            and v.current_status == VehicleStatus.AVAILABLE
        )

        fleet_manager_override(
            request_id,
            data=AllocationIn(
                fleet_manager_id="F001",
                vehicle_id=new_vehicle.vehicle_id
            )
        )

        # trip.token_id should now point to a new token
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.token_id != old_token_id

        # Old token should be marked as used/invalidated
        old_token = next((t for t in TOKENS if t.token_id == old_token_id), None)
        assert old_token is not None
        assert old_token.is_used is True


# ===========================================================================
# STAGE 6 — TRIP LIFECYCLE
# ===========================================================================

class TestTripLifecycle:

    def _get_allocated_trip_with_token(self) -> tuple[str, str]:
        """
        Helper — creates, approves and allocates a trip.
        Returns (request_id, token_value) ready for the driver to authenticate.
        """
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )
        trip = get_trip(request_id)
        assert trip is not None
        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None
        return request_id, token.token_value

    def _get_ongoing_trip(self) -> str:
        """Helper — returns a request_id for a trip that is already ONGOING."""
        request_id, token_value = self._get_allocated_trip_with_token()
        start_trip(request_id, token_value)
        return request_id

    def _get_arriving_trip(self) -> str:
        """Helper — returns a request_id for a trip that is already ARRIVING."""
        request_id = self._get_ongoing_trip()
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.assigned_driver_id is not None
        driver_mark_arrived(request_id, trip.assigned_driver_id)
        return request_id

    # -----------------------------------------------------------------------
    # START TRIP
    # -----------------------------------------------------------------------

    def test_driver_can_start_trip_with_valid_token(self):
        """Driver authenticates with the correct token — trip moves to ONGOING."""
        request_id, token_value = self._get_allocated_trip_with_token()

        result = start_trip(request_id, token_value)

        assert result["success"] is True
        assert result["status"] == TripStatus.ONGOING

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.ONGOING
        assert trip.started_at is not None

    def test_start_trip_with_wrong_token_fails(self):
        """Driver entering the wrong token cannot start the trip."""
        request_id, _ = self._get_allocated_trip_with_token()

        result = start_trip(request_id, "WRONG-TOKEN")

        assert result["success"] is False
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.ALLOCATED  # Still allocated, not started

    def test_cannot_start_non_allocated_trip(self):
        """A trip that is still PENDING cannot be started."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id  # PENDING

        result = start_trip(request_id, "any-token")

        assert result["success"] is False
        assert any("cannot be started" in e for e in result["errors"])

    def test_cannot_start_already_ongoing_trip(self):
        """A trip that is already ONGOING cannot be started again."""
        request_id = self._get_ongoing_trip()

        result = start_trip(request_id, "any-token")

        assert result["success"] is False
        assert any("cannot be started" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # GPS TRACKING
    # -----------------------------------------------------------------------

    def test_gps_coordinates_are_stored_on_ongoing_trip(self):
        """GPS update on an ongoing trip should store coordinates."""
        request_id = self._get_ongoing_trip()

        result = update_gps(request_id, latitude=-29.3167, longitude=27.4833)

        assert result["success"] is True
        assert result["current_latitude"] == -29.3167
        assert result["current_longitude"] == 27.4833
        assert result["total_points_recorded"] == 1

    def test_multiple_gps_updates_build_full_track(self):
        """Each GPS update should append to the route history."""
        request_id = self._get_ongoing_trip()

        update_gps(request_id, -29.3167, 27.4833)
        update_gps(request_id, -29.4000, 27.5000)
        result = update_gps(request_id, -29.5000, 27.6000)

        assert result["total_points_recorded"] == 3

        trip = get_trip(request_id)
        assert trip is not None
        assert len(trip.gps_track) == 3
        assert trip.current_latitude == -29.5000
        assert trip.current_longitude == 27.6000

    def test_gps_update_rejected_for_non_ongoing_trip(self):
        """GPS updates should only be accepted for ONGOING trips."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id  # PENDING

        result = update_gps(request_id, -29.3167, 27.4833)

        assert result["success"] is False
        assert any("not ongoing" in e for e in result["errors"])

    def test_invalid_latitude_is_rejected(self):
        """Latitude outside -90 to 90 should be rejected."""
        request_id = self._get_ongoing_trip()

        result = update_gps(request_id, latitude=95.0, longitude=27.4833)

        assert result["success"] is False
        assert any("Latitude" in e for e in result["errors"])

    def test_invalid_longitude_is_rejected(self):
        """Longitude outside -180 to 180 should be rejected."""
        request_id = self._get_ongoing_trip()

        result = update_gps(request_id, latitude=-29.3167, longitude=200.0)

        assert result["success"] is False
        assert any("Longitude" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # DRIVER MARKS ARRIVED
    # -----------------------------------------------------------------------

    def test_driver_can_mark_arrived(self):
        """Assigned driver marking arrival moves trip from ONGOING to ARRIVING."""
        request_id = self._get_ongoing_trip()
        trip = get_trip(request_id)
        assert trip is not None

        assert trip.assigned_driver_id is not None
        result = driver_mark_arrived(request_id, trip.assigned_driver_id)

        assert result["success"] is True
        assert result["status"] == TripStatus.ARRIVING

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.ARRIVING
        assert trip.arrived_at is not None

    def test_wrong_driver_cannot_mark_arrived(self):
        """A driver not assigned to the trip cannot mark it as arrived."""
        request_id = self._get_ongoing_trip()

        result = driver_mark_arrived(request_id, "D999")

        assert result["success"] is False
        assert any("not assigned" in e for e in result["errors"])

    def test_cannot_mark_arrived_if_not_ongoing(self):
        """Cannot mark arrival on a trip that hasn't started yet."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id  # PENDING

        result = driver_mark_arrived(request_id, "D001")

        assert result["success"] is False
        assert any("cannot be marked" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # EMPLOYEE CONFIRMS COMPLETION
    # -----------------------------------------------------------------------

    def test_employee_can_confirm_completion(self):
        """
        Employee confirming receipt moves trip from ARRIVING to COMPLETED
        and releases vehicle and driver back to AVAILABLE.
        """
        request_id = self._get_arriving_trip()
        trip = get_trip(request_id)
        assert trip is not None

        vehicle_id = trip.assigned_vehicle_id
        driver_id = trip.assigned_driver_id

        result = employee_confirm_completion(request_id, trip.user_id)

        assert result["success"] is True
        assert result["status"] == TripStatus.COMPLETED

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.COMPLETED
        assert trip.completed_at is not None

        # Vehicle and driver should now be free
        vehicle = next(v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id)
        driver = next(d for d in DRIVER_POOL if d.driver_id == driver_id)
        assert vehicle.current_status == VehicleStatus.AVAILABLE
        assert driver.status == DriverStatus.AVAILABLE

    def test_wrong_employee_cannot_confirm_completion(self):
        """Only the employee who requested the trip can confirm completion."""
        request_id = self._get_arriving_trip()

        result = employee_confirm_completion(request_id, "U999")

        assert result["success"] is False
        assert any("did not request" in e for e in result["errors"])

    def test_cannot_confirm_if_not_arriving(self):
        """Employee cannot confirm a trip that the driver hasn't marked arrived."""
        request_id = self._get_ongoing_trip()
        trip = get_trip(request_id)
        assert trip is not None

        result = employee_confirm_completion(request_id, trip.user_id)

        assert result["success"] is False
        assert any("ARRIVING" in e for e in result["errors"])

    def test_vehicle_not_released_until_employee_confirms(self):
        """
        Vehicle and driver should still be ON_TRIP when driver marks arrived.
        They should only be released after employee confirms.
        """
        request_id = self._get_ongoing_trip()
        trip = get_trip(request_id)
        assert trip is not None

        vehicle_id = trip.assigned_vehicle_id
        driver_id = trip.assigned_driver_id

        # Driver marks arrived — vehicle/driver should still be locked
        assert trip.assigned_driver_id is not None
        driver_mark_arrived(request_id, trip.assigned_driver_id)

        vehicle = next(v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id)
        driver = next(d for d in DRIVER_POOL if d.driver_id == driver_id)
        assert vehicle.current_status == VehicleStatus.ON_TRIP
        assert driver.status == DriverStatus.ON_TRIP

    # -----------------------------------------------------------------------
    # FULL FLOW
    # -----------------------------------------------------------------------

    def test_full_trip_lifecycle(self):
        """
        End-to-end test of the complete trip lifecycle:
        PENDING -> APPROVED -> ALLOCATED -> ONGOING -> ARRIVING -> COMPLETED
        """
        # Step 1 — Employee submits
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.PENDING

        # Step 2 — Admin approves (triggers auto-allocation)
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.ALLOCATED

        # Step 3 — Driver authenticates
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.token_id is not None
        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None
        start_trip(request_id, token.token_value)
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.ONGOING

        # Step 4 — GPS updates
        update_gps(request_id, -29.3167, 27.4833)
        update_gps(request_id, -29.4500, 27.5500)
        trip = get_trip(request_id)
        assert trip is not None
        assert len(trip.gps_track) == 2

        # Step 5 — Driver marks arrived
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.assigned_driver_id is not None
        driver_mark_arrived(request_id, trip.assigned_driver_id)
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.ARRIVING

        # Step 6 — Employee confirms
        trip = get_trip(request_id)
        assert trip is not None
        employee_confirm_completion(request_id, trip.user_id)
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.COMPLETED


# ===========================================================================
# STAGE 7 — DRIVER & VEHICLE STATE MANAGER
# ===========================================================================

class TestDriverVehicleStateManager:

    # -----------------------------------------------------------------------
    # VEHICLE READINESS SCORING
    # -----------------------------------------------------------------------

    def test_readiness_score_is_between_0_and_1(self):
        """Readiness score must always fall within valid range."""
        vehicle = VEHICLE_POOL[0]
        score = compute_vehicle_readiness(vehicle)
        assert 0.0 <= score <= 1.0

    def test_freshly_serviced_vehicle_scores_higher(self):
        """
        A vehicle serviced recently with low km since service should
        score higher than one that is overdue.
        """
        fresh = VEHICLE_POOL[0]
        fresh.last_service_date = datetime.now() - timedelta(days=10)
        fresh.last_service_odometer_km = fresh.odometer_km - 500  # 500km since service

        overdue = VEHICLE_POOL[1]
        overdue.last_service_date = datetime.now() - timedelta(days=300)
        overdue.last_service_odometer_km = overdue.odometer_km - 9000  # Near service limit

        fresh_score = compute_vehicle_readiness(fresh)
        overdue_score = compute_vehicle_readiness(overdue)

        assert fresh_score > overdue_score

    def test_vehicle_at_service_limit_has_low_mileage_factor(self):
        """
        A vehicle that has reached its service interval (10,000km since last service)
        should have a mileage factor of 0.0, pulling the overall score down.
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 20000.0
        vehicle.last_service_odometer_km = 10000.0  # Exactly at service limit

        score = compute_vehicle_readiness(vehicle)

        # Mileage factor is 0.0, but age and service factors still contribute
        # Score should be low but not necessarily 0.0
        assert score < 0.4

    def test_vehicle_with_no_service_record_scores_low(self):
        """A vehicle with no service history should score low due to worst-case assumptions."""
        vehicle = VEHICLE_POOL[0]
        vehicle.last_service_date = None
        vehicle.manufacture_date = None

        score = compute_vehicle_readiness(vehicle)

        # service_factor = 0.0 (no record), age_factor = 0.5 (unknown), mileage = 0.0 (no service)
        # score = (0.0 * 0.5) + (0.5 * 0.2) + (0.0 * 0.3) = 0.10
        assert score == pytest.approx(0.10, abs=0.01)

    def test_refresh_all_vehicle_readiness_updates_scores(self):
        """refresh_all_vehicle_readiness should update readiness_score on all vehicles."""
        # Set a known initial score
        for v in VEHICLE_POOL:
            v.readiness_score = 0.0

        results = refresh_all_vehicle_readiness()

        assert len(results) == len(VEHICLE_POOL)
        # All scores should have been updated from 0.0
        for v in VEHICLE_POOL:
            assert v.readiness_score > 0.0

    def test_older_vehicle_scores_lower_than_newer_on_age_factor(self):
        """A vehicle manufactured longer ago should score lower on the age factor."""
        new_vehicle = VEHICLE_POOL[0]
        new_vehicle.manufacture_date = datetime.now() - timedelta(days=365)      # 1 year old

        old_vehicle = VEHICLE_POOL[1]
        old_vehicle.manufacture_date = datetime.now() - timedelta(days=365 * 12) # 12 years old

        # Give both identical mileage and service dates to isolate age factor
        for v in [new_vehicle, old_vehicle]:
            v.last_service_date = datetime.now() - timedelta(days=30)
            v.odometer_km = 1000.0
            v.last_service_odometer_km = 0.0

        new_score = compute_vehicle_readiness(new_vehicle)
        old_score = compute_vehicle_readiness(old_vehicle)

        assert new_score > old_score

    # -----------------------------------------------------------------------
    # ODOMETER UPDATES
    # -----------------------------------------------------------------------

    def test_odometer_updates_correctly(self):
        """Odometer should increase by the km_travelled amount."""
        vehicle = VEHICLE_POOL[0]
        initial_odometer = vehicle.odometer_km

        result = update_vehicle_odometer(vehicle.vehicle_id, km_travelled=150.0)

        assert result["success"] is True
        assert result["new_odometer_km"] == initial_odometer + 150.0

    def test_readiness_recomputed_after_odometer_update(self):
        """
        After an odometer update, readiness_score on the vehicle
        should be recomputed immediately.
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.readiness_score = 0.99  # Set a known value

        update_vehicle_odometer(vehicle.vehicle_id, km_travelled=5000.0)

        # Score should have been recomputed — no longer 0.99
        assert vehicle.readiness_score != 0.99

    def test_negative_km_is_rejected(self):
        """Negative km_travelled should fail with a clear error."""
        result = update_vehicle_odometer(VEHICLE_POOL[0].vehicle_id, km_travelled=-50.0)

        assert result["success"] is False
        assert any("negative" in e for e in result["errors"])

    def test_odometer_update_for_unknown_vehicle_fails(self):
        """Updating odometer for a non-existent vehicle should fail cleanly."""
        result = update_vehicle_odometer("V999", km_travelled=100.0)

        assert result["success"] is False
        assert any("not found" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # VEHICLE SERVICE RECORDING
    # -----------------------------------------------------------------------

    def test_service_record_resets_km_since_service(self):
        """
        After recording a service, last_service_odometer_km should be
        updated to the current odometer — km since service becomes 0.
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 15000.0
        vehicle.last_service_odometer_km = 5000.0  # 10,000km since last service

        result = record_vehicle_service(vehicle.vehicle_id)

        assert result["success"] is True
        assert vehicle.last_service_odometer_km == 15000.0

    def test_readiness_improves_after_service(self):
        """
        A vehicle that was overdue for service should have a higher
        readiness score after being serviced.
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.last_service_date = datetime.now() - timedelta(days=350)  # Nearly a year
        vehicle.last_service_odometer_km = vehicle.odometer_km - 9500     # Near limit
        old_score = compute_vehicle_readiness(vehicle)

        record_vehicle_service(vehicle.vehicle_id)

        assert vehicle.readiness_score > old_score

    # -----------------------------------------------------------------------
    # DRIVER HOURS TRACKING
    # -----------------------------------------------------------------------

    def test_driver_hours_accumulate_correctly(self):
        """Hours should accumulate across multiple updates in the same period."""
        driver = DRIVER_POOL[0]
        driver.hours_driven_this_period = 0.0

        update_driver_hours(driver.driver_id, 5.0)
        update_driver_hours(driver.driver_id, 3.0)
        result = update_driver_hours(driver.driver_id, 2.0)

        assert result["success"] is True
        assert result["hours_driven_this_period"] == 10.0
        assert result["hours_remaining"] == MAX_DRIVER_HOURS_BIWEEKLY - 10.0

    def test_driver_suspended_when_hours_limit_reached(self):
        """
        A driver who reaches 60 hours in the biweekly period
        should be automatically suspended.
        """
        driver = DRIVER_POOL[0]
        driver.hours_driven_this_period = 58.0

        result = update_driver_hours(driver.driver_id, 3.0)  # Push over 60

        assert result["at_limit"] is True
        assert result["status"] == DriverStatus.SUSPENDED
        assert driver.status == DriverStatus.SUSPENDED

    def test_suspended_driver_not_available_for_allocation(self):
        """
        A suspended driver should not appear as available
        in the fleet availability snapshot.
        """
        driver = DRIVER_POOL[0]
        driver.hours_driven_this_period = 58.0
        update_driver_hours(driver.driver_id, 3.0)  # Suspend the driver

        snapshot = get_fleet_availability_snapshot()
        driver_ids = [d["driver_id"] for d in snapshot["drivers"]]

        assert driver.driver_id not in driver_ids

    def test_driver_hours_reset_after_biweekly_period(self):
        """
        When 14 days have passed since hours_period_start,
        hours should reset to 0 before adding new hours.
        """
        driver = DRIVER_POOL[0]
        driver.hours_driven_this_period = 45.0
        # Backdate period start to simulate 14 days passing
        driver.hours_period_start = datetime.now() - timedelta(days=15)

        result = update_driver_hours(driver.driver_id, 5.0)

        assert result["period_reset_applied"] is True
        # Hours should be 5.0 (reset to 0 then added 5.0), not 50.0
        assert result["hours_driven_this_period"] == 5.0

    def test_manual_reset_reinstates_suspended_driver(self):
        """
        Manually resetting a suspended driver's hours should
        set their status back to AVAILABLE.
        """
        driver = DRIVER_POOL[0]
        driver.status = DriverStatus.SUSPENDED
        driver.hours_driven_this_period = 62.0

        result = reset_driver_hours_manually(driver.driver_id)

        assert result["success"] is True
        assert driver.hours_driven_this_period == 0.0
        assert driver.status == DriverStatus.AVAILABLE

    def test_negative_hours_rejected(self):
        """Negative hours_driven should fail with a clear error."""
        result = update_driver_hours(DRIVER_POOL[0].driver_id, -2.0)

        assert result["success"] is False
        assert any("negative" in e for e in result["errors"])

    def test_hours_update_for_unknown_driver_fails(self):
        """Updating hours for a non-existent driver should fail cleanly."""
        result = update_driver_hours("D999", 5.0)

        assert result["success"] is False
        assert any("not found" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # FLEET AVAILABILITY SNAPSHOT
    # -----------------------------------------------------------------------

    def test_snapshot_only_includes_available_vehicles(self):
        """Snapshot should exclude vehicles that are ON_TRIP or MAINTENANCE."""
        VEHICLE_POOL[0].current_status = VehicleStatus.ON_TRIP
        VEHICLE_POOL[1].current_status = VehicleStatus.MAINTENANCE

        snapshot = get_fleet_availability_snapshot()
        vehicle_ids = [v["vehicle_id"] for v in snapshot["vehicles"]]

        assert "V001" not in vehicle_ids
        assert "V002" not in vehicle_ids

    def test_snapshot_only_includes_available_drivers(self):
        """Snapshot should exclude drivers who are ON_TRIP or SUSPENDED."""
        DRIVER_POOL[0].status = DriverStatus.ON_TRIP
        DRIVER_POOL[1].status = DriverStatus.SUSPENDED

        snapshot = get_fleet_availability_snapshot()
        driver_ids = [d["driver_id"] for d in snapshot["drivers"]]

        assert "D001" not in driver_ids
        assert "D002" not in driver_ids

    def test_snapshot_includes_km_since_last_service(self):
        """Snapshot should show km_since_last_service for each vehicle."""
        VEHICLE_POOL[0].odometer_km = 5000.0
        VEHICLE_POOL[0].last_service_odometer_km = 2000.0

        snapshot = get_fleet_availability_snapshot()
        v001 = next(
            (v for v in snapshot["vehicles"] if v["vehicle_id"] == "V001"), None
        )
        assert v001 is not None
        assert v001["km_since_last_service"] == 3000.0

    def test_snapshot_counts_match_lists(self):
        """vehicles_available count should match the length of the vehicles list."""
        snapshot = get_fleet_availability_snapshot()

        assert snapshot["vehicles_available"] == len(snapshot["vehicles"])
        assert snapshot["drivers_available"] == len(snapshot["drivers"])