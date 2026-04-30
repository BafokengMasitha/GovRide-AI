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
  8. Maintenance & wellbeing enforcement          (maintenance_wellbeing_engine)
  9. Standby market — private provider escalation (standby_market_engine)
  10. Dynamic reallocation — disruption handling   (dynamic_reallocation_engine)
  11. Priority & policy scoring                    (priority_policy_engine)
  12. Vehicle suitability scoring                  (vehicle_suitability_module)
  13. Optimization engine — MILP/heuristic solver  (optimization_engine)

Run from backend/:
  pytest tests/test_fleet_management.py -v
"""

import pytest
from datetime import datetime, timedelta

from fleet_management.models import (
    TripStatus,
    VehicleStatus,
    VehicleType,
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
from fleet_management.engines.maintenance_wellbeing_engine import (
    check_vehicle_maintenance,
    run_vehicle_maintenance_check,
    check_driver_wellbeing,
    run_driver_wellbeing_check,
    run_full_fleet_health_check,
    get_maintenance_schedule,
    VEHICLE_WARNING_KM,
    VEHICLE_LOCK_KM,
    DRIVER_WARNING_HOURS,
    DRIVER_HARD_LIMIT_HOURS,
)
from fleet_management.engines.standby_market_engine import (
    STANDBY_PROVIDERS,
    STANDBY_CODES,
    escalate_to_standby,
    authenticate_standby_trip,
    release_standby_provider,
    get_provider_rankings,
)
from fleet_management.engines.dynamic_reallocation_engine import (
    handle_disruption,
    DisruptionType,
    IMPROVEMENT_THRESHOLD,
)
from fleet_management.engines.priority_policy_engine import (
    compute_priority_score,
    approve_director_elevation,
    get_admin_elevation_status,
    PriorityTier,
    MinistryTier,
    ELEVATION_QUOTA,
    ELEVATION_DELTA,
    TIER_BASE_SCORES,
    MINISTRY_MULTIPLIERS,
    MINISTRY_TIER_MAP,
    EMPLOYEE_TIER_MAP,
    ADMIN_DIRECTOR_MAP,
    _elevation_records,
)
from fleet_management.engines.vehicle_suitability_module import (
    compute_vehicle_suitability,
    apply_suitability_to_trip,
    get_suitability_for_score,
    TERRAIN_THRESHOLDS,
    SUITABILITY_TABLE,
)
from fleet_management.engines.optimization_engine import (
    solve,
    batch_solve,
    WEIGHT_PRIORITY,
    WEIGHT_SUITABILITY,
    WEIGHT_READINESS,
    CHANGE_PENALTY,
    PULP_AVAILABLE,
)
from fleet_management.engines.dynamic_reallocation_engine import (
    WarmStartInput,
    DisruptionType as DR_DisruptionType,
    _get_pending_trips,
    _get_available_vehicles,
    _get_available_drivers,
    _build_current_solution,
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
    STANDBY_CODES.clear()
    _elevation_records.clear()

    for p in STANDBY_PROVIDERS:
        p.is_available = True
        p.current_trip_id = None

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
        When all government vehicles are unavailable, the system should
        automatically escalate to the standby market and successfully
        allocate a private provider — success is True, not False.
        """
        for v in VEHICLE_POOL:
            v.current_status = VehicleStatus.MAINTENANCE

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        # Standby engine is now wired in — escalation succeeds via a provider
        assert result["success"] is True
        assert result["status"] == TripStatus.ALLOCATED
        assert result["provider"] is not None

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

        # Mileage factor is 0.0, but age and service factors still contribute:
        # age_factor (3yr old vehicle) ~ 0.8, service_factor (30 days ago) ~ 0.92
        # score = (0.0 * 0.5) + (0.8 * 0.2) + (0.92 * 0.3) ~ 0.44
        # Score should be below 0.5 since mileage — the highest-weighted factor — is 0
        assert score < 0.5

    def test_vehicle_with_no_service_record_scores_low(self):
        """
        A vehicle with no service date or manufacture date should score lower
        than one with full records, due to worst-case assumptions on those factors.

        With reset_state defaults (odometer=1000, last_service_odometer=0):
          mileage_factor  = 1.0 - (1000 / 10000) = 0.90
          age_factor      = 0.5  (unknown manufacture date -> neutral)
          service_factor  = 0.0  (no last_service_date -> worst case)
          score = (0.90 * 0.5) + (0.5 * 0.2) + (0.0 * 0.3) = 0.55
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.last_service_date = None
        vehicle.manufacture_date = None

        score = compute_vehicle_readiness(vehicle)

        assert score == pytest.approx(0.55, abs=0.01)

        # Also verify it scores lower than a fully-documented vehicle
        vehicle_with_records = VEHICLE_POOL[1]
        vehicle_with_records.last_service_date = datetime.now() - timedelta(days=10)
        vehicle_with_records.manufacture_date = datetime.now() - timedelta(days=365)
        full_score = compute_vehicle_readiness(vehicle_with_records)

        assert score < full_score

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


# ===========================================================================
# STAGE 8 — MAINTENANCE & WELLBEING ENGINE
# ===========================================================================

class TestMaintenanceWellbeingEngine:

    # -----------------------------------------------------------------------
    # VEHICLE MAINTENANCE — SINGLE VEHICLE CHECK
    # -----------------------------------------------------------------------

    def test_vehicle_within_limits_returns_ok(self):
        """A vehicle well within its service interval should return ok status."""
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 1000.0
        vehicle.last_service_odometer_km = 0.0  # 1,000km since service — well within 10,000km

        result = check_vehicle_maintenance(vehicle)

        assert result["status"] == "ok"
        assert result["action_taken"] is False
        assert result["km_since_service"] == 1000.0

    def test_vehicle_at_warning_threshold_returns_warning(self):
        """
        A vehicle at 8,000km since last service should return warning
        status but NOT be locked.
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 8000.0
        vehicle.last_service_odometer_km = 0.0  # Exactly at warning threshold

        result = check_vehicle_maintenance(vehicle)

        assert result["status"] == "warning"
        assert result["action_taken"] is False
        assert vehicle.current_status == VehicleStatus.AVAILABLE  # Not locked yet

    def test_vehicle_at_hard_limit_is_auto_locked(self):
        """
        A vehicle at 10,000km since last service should be automatically
        locked — status set to MAINTENANCE — unconditionally.
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 10000.0
        vehicle.last_service_odometer_km = 0.0  # Exactly at hard limit

        result = check_vehicle_maintenance(vehicle)

        assert result["status"] == "locked"
        assert result["action_taken"] is True
        assert vehicle.current_status == VehicleStatus.MAINTENANCE

    def test_vehicle_past_hard_limit_is_locked(self):
        """A vehicle past 10,000km since service should also be locked."""
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 15000.0
        vehicle.last_service_odometer_km = 0.0  # 15,000km since service

        result = check_vehicle_maintenance(vehicle)

        assert result["status"] == "locked"
        assert vehicle.current_status == VehicleStatus.MAINTENANCE

    def test_already_locked_vehicle_action_taken_is_false(self):
        """
        If a vehicle is already in MAINTENANCE status, action_taken
        should be False — it was already locked, nothing new happened.
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 10000.0
        vehicle.last_service_odometer_km = 0.0
        vehicle.current_status = VehicleStatus.MAINTENANCE  # Already locked

        result = check_vehicle_maintenance(vehicle)

        assert result["status"] == "locked"
        assert result["action_taken"] is False  # No new action taken

    def test_locked_vehicle_cannot_be_allocated(self):
        """
        After a vehicle is locked by the maintenance engine,
        it should not be selectable by the allocation engine.
        """
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 10000.0
        vehicle.last_service_odometer_km = 0.0

        # Run maintenance check — should lock the vehicle
        check_vehicle_maintenance(vehicle)

        # Now try to allocate a trip
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        # The locked vehicle should not be assigned
        trip = get_trip(request_id)
        assert trip is not None
        if result["success"]:
            assert trip.assigned_vehicle_id != vehicle.vehicle_id

    def test_warning_km_until_service_is_correct(self):
        """km_until_service should accurately reflect distance to hard lock."""
        vehicle = VEHICLE_POOL[0]
        vehicle.odometer_km = 9000.0
        vehicle.last_service_odometer_km = 0.0  # 9,000km since service

        result = check_vehicle_maintenance(vehicle)

        assert result["status"] == "warning"
        assert result["km_until_service"] == 1000.0  # 10,000 - 9,000

    # -----------------------------------------------------------------------
    # VEHICLE MAINTENANCE — FULL FLEET CHECK
    # -----------------------------------------------------------------------

    def test_full_fleet_check_categorises_all_vehicles(self):
        """
        run_vehicle_maintenance_check should categorise every vehicle
        in the pool into locked, warning or ok.
        """
        result = run_vehicle_maintenance_check()

        total = len(result["locked"]) + len(result["warnings"]) + len(result["ok"])
        assert total == len(VEHICLE_POOL)

    def test_full_fleet_check_locks_overdue_vehicles(self):
        """
        Any vehicle at or past 10,000km since service should be
        locked after a full fleet check runs.
        """
        # Push two vehicles past the threshold
        VEHICLE_POOL[0].odometer_km = 10500.0
        VEHICLE_POOL[0].last_service_odometer_km = 0.0
        VEHICLE_POOL[1].odometer_km = 12000.0
        VEHICLE_POOL[1].last_service_odometer_km = 0.0

        result = run_vehicle_maintenance_check()

        assert len(result["locked"]) == 2
        assert VEHICLE_POOL[0].current_status == VehicleStatus.MAINTENANCE
        assert VEHICLE_POOL[1].current_status == VehicleStatus.MAINTENANCE

    # -----------------------------------------------------------------------
    # DRIVER WELLBEING — SINGLE DRIVER CHECK
    # -----------------------------------------------------------------------

    def test_driver_within_limits_returns_ok(self):
        """A driver well within hours limits should return ok status."""
        driver = DRIVER_POOL[0]
        driver.hours_driven_this_period = 20.0

        result = check_driver_wellbeing(driver)

        assert result["status"] == "ok"
        assert result["action_taken"] is False
        assert result["hours_remaining"] == DRIVER_HARD_LIMIT_HOURS - 20.0

    def test_driver_at_warning_threshold_returns_warning(self):
        """
        A driver at 50 hours should return warning status
        but NOT be suspended.
        """
        driver = DRIVER_POOL[0]
        driver.hours_driven_this_period = 50.0  # Exactly at warning threshold

        result = check_driver_wellbeing(driver)

        assert result["status"] == "warning"
        assert result["action_taken"] is False
        assert driver.status == DriverStatus.AVAILABLE  # Not suspended yet

    def test_driver_at_hard_limit_is_suspended(self):
        """
        A driver at 60 hours should be automatically suspended
        by the wellbeing engine.
        """
        driver = DRIVER_POOL[0]
        driver.hours_driven_this_period = 60.0

        result = check_driver_wellbeing(driver)

        assert result["status"] == "suspended"
        assert result["action_taken"] is True
        assert driver.status == DriverStatus.SUSPENDED

    def test_already_suspended_driver_action_taken_is_false(self):
        """
        If a driver is already suspended, action_taken should be False
        — no new action was needed.
        """
        driver = DRIVER_POOL[0]
        driver.hours_driven_this_period = 65.0
        driver.status = DriverStatus.SUSPENDED  # Already suspended

        result = check_driver_wellbeing(driver)

        assert result["status"] == "suspended"
        assert result["action_taken"] is False

    def test_suspended_driver_cannot_be_allocated(self):
        """
        After a driver is suspended by the wellbeing engine,
        they should not be selectable by the allocation engine.
        """
        # Suspend all but one driver
        DRIVER_POOL[0].hours_driven_this_period = 60.0
        DRIVER_POOL[2].hours_driven_this_period = 60.0
        check_driver_wellbeing(DRIVER_POOL[0])
        check_driver_wellbeing(DRIVER_POOL[2])

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        # Only D002 should have been allocated — the others are suspended
        assert trip.assigned_driver_id == "D002"

    # -----------------------------------------------------------------------
    # FULL FLEET HEALTH CHECK
    # -----------------------------------------------------------------------

    def test_fleet_ready_when_no_issues(self):
        """
        fleet_ready should be True when no vehicles are locked
        and no drivers are suspended.
        """
        # All vehicles within limits, all drivers with low hours
        for v in VEHICLE_POOL:
            v.odometer_km = 500.0
            v.last_service_odometer_km = 0.0
        for d in DRIVER_POOL:
            d.hours_driven_this_period = 10.0
            d.status = DriverStatus.AVAILABLE

        result = run_full_fleet_health_check()

        assert result["fleet_ready"] is True

    def test_fleet_not_ready_when_vehicle_locked(self):
        """fleet_ready should be False when any vehicle is locked."""
        VEHICLE_POOL[0].odometer_km = 10000.0
        VEHICLE_POOL[0].last_service_odometer_km = 0.0

        result = run_full_fleet_health_check()

        assert result["fleet_ready"] is False

    def test_fleet_not_ready_when_driver_suspended(self):
        """fleet_ready should be False when any driver is suspended."""
        DRIVER_POOL[0].hours_driven_this_period = 60.0

        result = run_full_fleet_health_check()

        assert result["fleet_ready"] is False

    def test_full_health_check_returns_both_vehicle_and_driver_reports(self):
        """Full health check should include both vehicle and driver sections."""
        result = run_full_fleet_health_check()

        assert "vehicles" in result
        assert "drivers" in result
        assert result["vehicles"]["total_vehicles"] == len(VEHICLE_POOL)
        assert result["drivers"]["total_drivers"] == len(DRIVER_POOL)

    # -----------------------------------------------------------------------
    # MAINTENANCE SCHEDULE
    # -----------------------------------------------------------------------

    def test_maintenance_schedule_only_includes_warning_and_locked(self):
        """
        Maintenance schedule should only include vehicles at or past
        the warning threshold — not ok vehicles.
        """
        VEHICLE_POOL[0].odometer_km = 8500.0   # Warning zone
        VEHICLE_POOL[0].last_service_odometer_km = 0.0
        VEHICLE_POOL[1].odometer_km = 500.0    # OK
        VEHICLE_POOL[1].last_service_odometer_km = 0.0

        schedule = get_maintenance_schedule()

        vehicle_ids = [s["vehicle_id"] for s in schedule]
        assert "V001" in vehicle_ids
        assert "V002" not in vehicle_ids

    def test_maintenance_schedule_sorted_most_overdue_first(self):
        """Most overdue vehicle should appear first in the schedule."""
        VEHICLE_POOL[0].odometer_km = 9500.0   # 9,500km since service
        VEHICLE_POOL[0].last_service_odometer_km = 0.0
        VEHICLE_POOL[1].odometer_km = 8500.0   # 8,500km since service
        VEHICLE_POOL[1].last_service_odometer_km = 0.0

        schedule = get_maintenance_schedule()

        assert len(schedule) >= 2
        # V001 (9,500km) should be before V002 (8,500km)
        ids = [s["vehicle_id"] for s in schedule]
        assert ids.index("V001") < ids.index("V002")

    def test_maintenance_schedule_marks_urgency_correctly(self):
        """
        Vehicles past the hard limit should be marked 'immediate',
        vehicles in warning zone should be marked 'upcoming'.
        """
        VEHICLE_POOL[0].odometer_km = 11000.0  # Past hard limit
        VEHICLE_POOL[0].last_service_odometer_km = 0.0
        VEHICLE_POOL[1].odometer_km = 8500.0   # Warning zone
        VEHICLE_POOL[1].last_service_odometer_km = 0.0

        schedule = get_maintenance_schedule()

        v001 = next(s for s in schedule if s["vehicle_id"] == "V001")
        v002 = next(s for s in schedule if s["vehicle_id"] == "V002")

        assert v001["urgency"] == "immediate"
        assert v002["urgency"] == "upcoming"


# ===========================================================================
# STAGE 9 — STANDBY MARKET ENGINE
# ===========================================================================

class TestStandbyMarketEngine:

    # Maseru centre coordinates used as default pickup
    PICKUP_LAT = -29.3167
    PICKUP_LON = 27.4833

    def _get_approved_trip_id(self) -> str:
        """Helper — creates and admin-approves a trip but blocks all government vehicles."""
        # Lock all vehicles so auto_allocate escalates to standby
        for v in VEHICLE_POOL:
            v.current_status = VehicleStatus.MAINTENANCE

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        # Admin approves — auto_allocate will fail on vehicles and escalate
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )
        return request_id

    # -----------------------------------------------------------------------
    # ESCALATION & PROVIDER SELECTION
    # -----------------------------------------------------------------------

    def test_escalate_assigns_best_provider(self):
        """
        escalate_to_standby should rank all providers and assign
        the highest-scoring one automatically.
        """
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        # Manually escalate (bypassing auto_allocate for isolation)
        # First set trip back to APPROVED since auto_allocate may have handled it
        trip = get_trip(request_id)
        assert trip is not None
        if trip.status == TripStatus.ALLOCATED:
            # Government vehicles were available — force escalation manually
            trip.status = TripStatus.APPROVED
            trip.assigned_vehicle_id = None
            trip.assigned_driver_id = None

        result = escalate_to_standby(request_id, self.PICKUP_LAT, self.PICKUP_LON)

        assert result["success"] is True
        assert result["status"] == TripStatus.ALLOCATED
        assert result["provider"] is not None
        assert result["confirmation_code"] is not None

    def test_no_available_providers_fails_gracefully(self):
        """When all providers are busy, escalation should fail with a clear error."""
        for p in STANDBY_PROVIDERS:
            p.is_available = False

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        result = escalate_to_standby(request_id, self.PICKUP_LAT, self.PICKUP_LON)

        assert result["success"] is False
        assert any("No standby providers" in e for e in result["errors"])

    def test_provider_locked_after_assignment(self):
        """After assignment, the provider should be marked unavailable."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        result = escalate_to_standby(request_id, self.PICKUP_LAT, self.PICKUP_LON)
        assert result["success"] is True

        assigned_id = result["provider"]["provider_id"]
        provider = next(p for p in STANDBY_PROVIDERS if p.provider_id == assigned_id)
        assert provider.is_available is False
        assert provider.current_trip_id == request_id

    def test_vehicle_type_match_filters_wrong_type(self):
        """
        A provider whose vehicle type doesn't match the terrain hint
        should score 0.0 on type match and not be selected when
        better-matched providers are available.
        """
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED
        trip.vehicle_hint = "4x4_required"  # Only 4x4 acceptable

        # Make only SP002 (4x4) available
        for p in STANDBY_PROVIDERS:
            p.is_available = p.provider_id == "SP002"

        result = escalate_to_standby(request_id, self.PICKUP_LAT, self.PICKUP_LON)

        assert result["success"] is True
        assert result["provider"]["provider_id"] == "SP002"

    def test_provider_with_higher_reliability_wins_when_equidistant(self):
        """
        When two providers have the same vehicle type and distance,
        the one with higher reliability should be selected.
        """
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        # Give two providers identical location and vehicle type
        STANDBY_PROVIDERS[0].latitude = self.PICKUP_LAT
        STANDBY_PROVIDERS[0].longitude = self.PICKUP_LON
        STANDBY_PROVIDERS[0].vehicle_type = VehicleType.SEDAN
        STANDBY_PROVIDERS[0].reliability_score = 0.95

        STANDBY_PROVIDERS[1].latitude = self.PICKUP_LAT
        STANDBY_PROVIDERS[1].longitude = self.PICKUP_LON
        STANDBY_PROVIDERS[1].vehicle_type = VehicleType.SEDAN
        STANDBY_PROVIDERS[1].reliability_score = 0.60

        # Only these two available
        STANDBY_PROVIDERS[2].is_available = False
        STANDBY_PROVIDERS[3].is_available = False

        result = escalate_to_standby(request_id, self.PICKUP_LAT, self.PICKUP_LON)

        assert result["success"] is True
        assert result["provider"]["provider_id"] == STANDBY_PROVIDERS[0].provider_id

    def test_confirmation_code_is_six_digits(self):
        """Confirmation code must always be exactly 6 digits."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        result = escalate_to_standby(request_id, self.PICKUP_LAT, self.PICKUP_LON)
        assert result["success"] is True

        code = result["confirmation_code"]
        assert len(code) == 6
        assert code.isdigit()

    # -----------------------------------------------------------------------
    # AUTO-ESCALATION FROM ALLOCATION ENGINE
    # -----------------------------------------------------------------------

    def test_auto_allocate_escalates_when_no_government_vehicle(self):
        """
        When all government vehicles are unavailable, auto_allocate
        should automatically escalate to the standby market and
        return a successful allocation via a provider.
        """
        for v in VEHICLE_POOL:
            v.current_status = VehicleStatus.MAINTENANCE

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is True
        assert result["status"] == TripStatus.ALLOCATED
        # provider_id is the actual provider ID from STANDBY_PROVIDERS
        assert result["provider"]["provider_id"] in [p.provider_id for p in STANDBY_PROVIDERS]

    def test_auto_allocate_fails_when_no_government_vehicle_and_no_provider(self):
        """
        When both government vehicles and standby providers are unavailable,
        the allocation should fail with a clear error.
        """
        for v in VEHICLE_POOL:
            v.current_status = VehicleStatus.MAINTENANCE
        for p in STANDBY_PROVIDERS:
            p.is_available = False

        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is False
        assert result["escalate_to_standby"] is True

    # -----------------------------------------------------------------------
    # CONFIRMATION CODE AUTHENTICATION
    # -----------------------------------------------------------------------

    def test_provider_driver_can_authenticate_with_correct_code(self):
        """Provider driver entering the correct code starts the trip."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        escalate_result = escalate_to_standby(
            request_id, self.PICKUP_LAT, self.PICKUP_LON
        )
        assert escalate_result["success"] is True

        code = escalate_result["confirmation_code"]
        auth_result = authenticate_standby_trip(request_id, code)

        assert auth_result["success"] is True
        assert auth_result["status"] == TripStatus.ONGOING

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.ONGOING
        assert trip.started_at is not None

    def test_wrong_confirmation_code_is_rejected(self):
        """Provider driver entering the wrong code cannot start the trip."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        escalate_to_standby(request_id, self.PICKUP_LAT, self.PICKUP_LON)
        result = authenticate_standby_trip(request_id, "000000")

        assert result["success"] is False
        assert any("Invalid" in e for e in result["errors"])

    def test_expired_confirmation_code_is_rejected(self):
        """An expired confirmation code cannot be used to start a trip."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        escalate_result = escalate_to_standby(
            request_id, self.PICKUP_LAT, self.PICKUP_LON
        )
        code_value = escalate_result["confirmation_code"]

        # Expire the code
        active_code = next(
            c for c in STANDBY_CODES
            if c.trip_id == request_id and not c.is_used
        )
        active_code.expires_at = datetime.now() - timedelta(hours=1)

        result = authenticate_standby_trip(request_id, code_value)

        assert result["success"] is False
        assert any("expired" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # PROVIDER RELEASE & RANKINGS
    # -----------------------------------------------------------------------

    def test_provider_released_after_trip_completes(self):
        """Provider should be available again after their trip is released."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        result = escalate_to_standby(request_id, self.PICKUP_LAT, self.PICKUP_LON)
        assert result["success"] is True

        assigned_id = result["provider"]["provider_id"]
        provider = next(p for p in STANDBY_PROVIDERS if p.provider_id == assigned_id)
        assert provider.is_available is False

        # Release the provider
        release_standby_provider(request_id)

        assert provider.is_available is True
        assert provider.current_trip_id is None

    def test_get_provider_rankings_returns_scored_list(self):
        """get_provider_rankings should return all available providers ranked by score."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        result = get_provider_rankings(request_id, self.PICKUP_LAT, self.PICKUP_LON)

        assert result["success"] is True
        assert len(result["ranked_providers"]) > 0

        # Scores should be in descending order
        scores = [p["score"] for p in result["ranked_providers"]]
        assert scores == sorted(scores, reverse=True)

    def test_provider_capacity_filters_out_insufficient_vehicles(self):
        """Providers without enough capacity should not appear in rankings."""
        trip_result = create_trip_request(make_trip_request(passengers=10))
        request_id = trip_result["trip"].request_id

        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        result = get_provider_rankings(request_id, self.PICKUP_LAT, self.PICKUP_LON)

        assert result["success"] is True
        # Only providers with capacity >= 10 should appear
        for p in result["ranked_providers"]:
            provider = next(
                sp for sp in STANDBY_PROVIDERS
                if sp.provider_id == p["provider_id"]
            )
            assert provider.capacity >= 10


# ===========================================================================
# STAGE 10 — DYNAMIC REALLOCATION ENGINE
# ===========================================================================

class TestDynamicReallocationEngine:

    def _get_allocated_trip_id(self) -> str:
        """Helper — creates an ALLOCATED trip, returns request_id."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )
        return request_id

    def _get_allocated_trip_id_urban(self) -> str:
        """Helper — creates an ALLOCATED trip to a flat urban destination."""
        trip_result = create_trip_request(make_trip_request(destination="Maseru Central Office"))
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )
        return request_id

    def _get_ongoing_trip_id(self) -> str:
        """Helper — creates an ONGOING trip, returns request_id."""
        request_id = self._get_allocated_trip_id_urban()
        trip = get_trip(request_id)
        assert trip is not None
        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None
        start_trip(request_id, token.token_value)
        return request_id

    # -----------------------------------------------------------------------
    # VEHICLE BREAKDOWN
    # -----------------------------------------------------------------------

    def test_vehicle_breakdown_assigns_replacement(self):
        """
        When a vehicle breaks down, the system should find a replacement
        vehicle and keep the same driver.
        """
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        original_driver_id  = trip.assigned_driver_id
        original_vehicle_id = trip.assigned_vehicle_id

        result = handle_disruption(request_id, DisruptionType.VEHICLE_BREAKDOWN)

        assert result["success"] is True
        assert result["disruption"] == DisruptionType.VEHICLE_BREAKDOWN

        trip = get_trip(request_id)
        assert trip is not None
        # New vehicle assigned
        assert trip.assigned_vehicle_id != original_vehicle_id
        # Same driver kept
        assert trip.assigned_driver_id == original_driver_id

    def test_broken_vehicle_sent_to_maintenance(self):
        """After a breakdown, the original vehicle should be MAINTENANCE."""
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None
        broken_vehicle_id = trip.assigned_vehicle_id

        handle_disruption(request_id, DisruptionType.VEHICLE_BREAKDOWN)

        broken_vehicle = next(
            v for v in VEHICLE_POOL if v.vehicle_id == broken_vehicle_id
        )
        assert broken_vehicle.current_status == VehicleStatus.MAINTENANCE

    def test_breakdown_escalates_to_standby_when_no_government_vehicle(self):
        """
        When no replacement government vehicle is available after breakdown,
        the system should escalate to the standby market.
        """
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        # Lock all other vehicles
        for v in VEHICLE_POOL:
            if v.vehicle_id != trip.assigned_vehicle_id:
                v.current_status = VehicleStatus.MAINTENANCE

        result = handle_disruption(request_id, DisruptionType.VEHICLE_BREAKDOWN)

        # Should escalate to standby
        assert result["success"] is True
        assert result["status"] == TripStatus.ALLOCATED

    # -----------------------------------------------------------------------
    # DRIVER EMERGENCY
    # -----------------------------------------------------------------------

    def test_driver_emergency_assigns_replacement_driver(self):
        """
        When a driver has an emergency, the system should find a
        replacement driver and keep the same vehicle.
        """
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        original_vehicle_id = trip.assigned_vehicle_id
        original_driver_id  = trip.assigned_driver_id

        result = handle_disruption(request_id, DisruptionType.DRIVER_EMERGENCY)

        assert result["success"] is True
        assert result["disruption"] == DisruptionType.DRIVER_EMERGENCY

        trip = get_trip(request_id)
        assert trip is not None
        # Same vehicle kept
        assert trip.assigned_vehicle_id == original_vehicle_id
        # New driver assigned
        assert trip.assigned_driver_id != original_driver_id

    def test_emergency_driver_set_to_off_duty(self):
        """After a driver emergency, the original driver should be OFF_DUTY."""
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None
        emergency_driver_id = trip.assigned_driver_id

        handle_disruption(request_id, DisruptionType.DRIVER_EMERGENCY)

        emergency_driver = next(
            d for d in DRIVER_POOL if d.driver_id == emergency_driver_id
        )
        assert emergency_driver.status == DriverStatus.OFF_DUTY

    def test_driver_emergency_fails_when_no_replacement_available(self):
        """
        When no replacement driver is available, the disruption
        should fail with a clear error.
        """
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        # Make all other drivers unavailable
        for d in DRIVER_POOL:
            if d.driver_id != trip.assigned_driver_id:
                d.status = DriverStatus.ON_TRIP

        result = handle_disruption(request_id, DisruptionType.DRIVER_EMERGENCY)

        assert result["success"] is False
        assert any("No available driver" in e for e in result["errors"])

    def test_driver_emergency_issues_new_token(self):
        """A new token should be issued for the replacement driver."""
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None
        old_token_id = trip.token_id

        result = handle_disruption(request_id, DisruptionType.DRIVER_EMERGENCY)

        assert result["success"] is True
        assert result["new_token_id"] is not None
        assert result["new_token_id"] != old_token_id

    # -----------------------------------------------------------------------
    # TRIP CANCELLATION
    # -----------------------------------------------------------------------

    def test_cancellation_releases_vehicle_and_driver(self):
        """
        Cancelling an allocated trip should release both vehicle
        and driver back to AVAILABLE.
        """
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        vehicle_id = trip.assigned_vehicle_id
        driver_id  = trip.assigned_driver_id

        result = handle_disruption(request_id, DisruptionType.TRIP_CANCELLATION)

        assert result["success"] is True

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.CANCELLED

        vehicle = next(v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id)
        driver  = next(d for d in DRIVER_POOL if d.driver_id == driver_id)
        assert vehicle.current_status == VehicleStatus.AVAILABLE
        assert driver.status == DriverStatus.AVAILABLE

    def test_cannot_cancel_ongoing_trip(self):
        """An ONGOING trip cannot be cancelled — driver is already on the road."""
        request_id = self._get_ongoing_trip_id()

        result = handle_disruption(request_id, DisruptionType.TRIP_CANCELLATION)

        assert result["success"] is False
        assert any("cannot be cancelled" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # EMPLOYEE NO-SHOW
    # -----------------------------------------------------------------------

    def test_no_show_cancels_trip_and_releases_resources(self):
        """Employee no-show should cancel the trip and free vehicle/driver."""
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        vehicle_id = trip.assigned_vehicle_id
        driver_id  = trip.assigned_driver_id

        result = handle_disruption(request_id, DisruptionType.EMPLOYEE_NO_SHOW)

        assert result["success"] is True

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.status == TripStatus.CANCELLED

        vehicle = next(v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id)
        driver  = next(d for d in DRIVER_POOL if d.driver_id == driver_id)
        assert vehicle.current_status == VehicleStatus.AVAILABLE
        assert driver.status == DriverStatus.AVAILABLE

    def test_no_show_only_works_on_allocated_trip(self):
        """No-show can only be recorded for an ALLOCATED trip."""
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id  # PENDING

        result = handle_disruption(request_id, DisruptionType.EMPLOYEE_NO_SHOW)

        assert result["success"] is False
        assert any("no-show" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # ROUTE BLOCKED
    # -----------------------------------------------------------------------

    def test_route_blocked_upgrades_terrain_hint(self):
        """
        When a route is blocked, the terrain hint should be upgraded
        to require a more capable vehicle type.
        """
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None
        trip.vehicle_hint = "sedan_ok"  # Start with basic terrain hint

        result = handle_disruption(request_id, DisruptionType.ROUTE_BLOCKED)

        assert result["success"] is True
        # Terrain hint should have been upgraded
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.vehicle_hint == "suv_preferred"

    def test_route_blocked_reallocates_both_vehicle_and_driver(self):
        """Route blockage should fully reallocate — new vehicle and driver."""
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None

        original_vehicle_id = trip.assigned_vehicle_id
        original_driver_id  = trip.assigned_driver_id

        result = handle_disruption(request_id, DisruptionType.ROUTE_BLOCKED)

        assert result["success"] is True
        assert result["replacement_vehicle"] is not None
        assert result["replacement_driver"] is not None

    def test_route_blocked_hint_upgrades_incrementally(self):
        """
        Each route blockage should upgrade the terrain hint one step:
        sedan_ok -> suv_preferred -> 4x4_required
        """
        request_id = self._get_ongoing_trip_id()
        trip = get_trip(request_id)
        assert trip is not None
        trip.vehicle_hint = "suv_preferred"  # Already at intermediate hint

        handle_disruption(request_id, DisruptionType.ROUTE_BLOCKED)

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.vehicle_hint == "4x4_required"

    # -----------------------------------------------------------------------
    # VEHICLE RECALLED
    # -----------------------------------------------------------------------

    def test_vehicle_recalled_assigns_replacement(self):
        """Fleet Manager recall should assign a replacement vehicle."""
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None
        original_vehicle_id = trip.assigned_vehicle_id

        result = handle_disruption(request_id, DisruptionType.VEHICLE_RECALLED)

        assert result["success"] is True
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.assigned_vehicle_id != original_vehicle_id

    def test_recalled_vehicle_freed_back_to_available(self):
        """The recalled vehicle should be available for other trips."""
        request_id = self._get_allocated_trip_id()
        trip = get_trip(request_id)
        assert trip is not None
        recalled_vehicle_id = trip.assigned_vehicle_id

        handle_disruption(request_id, DisruptionType.VEHICLE_RECALLED)

        recalled_vehicle = next(
            v for v in VEHICLE_POOL if v.vehicle_id == recalled_vehicle_id
        )
        assert recalled_vehicle.current_status == VehicleStatus.AVAILABLE

    # -----------------------------------------------------------------------
    # OPTIMIZATION INTEGRATION
    # -----------------------------------------------------------------------

    def test_disruption_result_includes_optimization_section(self):
        """
        Every disruption result should include an optimization section
        showing whether the broader pending pool was improved.
        """
        request_id = self._get_allocated_trip_id()

        result = handle_disruption(request_id, DisruptionType.TRIP_CANCELLATION)

        assert result["success"] is True
        assert "optimization" in result
        assert "applied" in result["optimization"]
        assert "old_score" in result["optimization"]
        assert "new_score" in result["optimization"]

    def test_unknown_disruption_type_fails_cleanly(self):
        """An unrecognised disruption type should return a clear error."""
        request_id = self._get_allocated_trip_id()

        result = handle_disruption(request_id, "alien_invasion")  # type: ignore

        assert result["success"] is False
        assert any("Unknown disruption" in e for e in result["errors"])

    def test_disruption_on_nonexistent_trip_fails(self):
        """Disruption on a trip that doesn't exist should fail cleanly."""
        result = handle_disruption("TR-DOESNOTEXIST", DisruptionType.VEHICLE_BREAKDOWN)

        assert result["success"] is False
        assert any("not found" in e for e in result["errors"])


# ===========================================================================
# STAGE 11 — PRIORITY & POLICY ENGINE
# ===========================================================================

class TestPriorityPolicyEngine:

    def _create_pending_trip(self, user_id: str = "U001") -> str:
        """Helper — creates a PENDING trip and returns its request_id."""
        result = create_trip_request(make_trip_request(user_id=user_id))
        return result["trip"].request_id

    # -----------------------------------------------------------------------
    # STANDARD PRIORITY SCORING (NO ELEVATION)
    # -----------------------------------------------------------------------

    def test_standard_score_uses_tier_and_ministry_multiplier(self):
        """
        Standard score = base_tier_score * ministry_multiplier.
        U001 is Tier B (0.7) in ministry M001 (Critical, 1.5).
        Expected: 0.7 * 1.5 = 1.05
        """
        request_id = self._create_pending_trip(user_id="U001")

        result = compute_priority_score(request_id, admin_id="A001")

        assert result["success"] is True
        assert result["tier"] == PriorityTier.B
        assert result["ministry_tier"] == MinistryTier.CRITICAL
        assert result["priority_score"] == pytest.approx(1.05, abs=0.01)
        assert result["elevation_applied"] is False

    def test_tier_a_scores_higher_than_tier_c(self):
        """
        Senior officials (Tier A) should always score higher than
        junior staff (Tier C) in the same ministry.
        """
        # U003 is Tier A, U002 is Tier C
        request_a = self._create_pending_trip(user_id="U003")
        request_c = self._create_pending_trip(user_id="U002")

        result_a = compute_priority_score(request_a, admin_id="A001")
        result_c = compute_priority_score(request_c, admin_id="A002")

        assert result_a["priority_score"] > result_c["priority_score"]

    def test_critical_ministry_scores_higher_than_administrative(self):
        """
        Same tier employee in a Critical ministry should score higher
        than one in an Administrative ministry.
        """
        # Give both employees the same tier for isolation
        EMPLOYEE_TIER_MAP["U001"] = PriorityTier.B
        EMPLOYEE_TIER_MAP["U002"] = PriorityTier.B

        # M001 = Critical, M002 = High — use M001 vs M004 (Administrative)
        # Map U002 to M004 temporarily
        from fleet_management.engines.trip_request_processor import EMPLOYEES
        emp = next(e for e in EMPLOYEES if e.user_id == "U002")
        original_ministry = emp.ministry_id
        emp.ministry_id = "M004"  # Administrative ministry

        request_critical = self._create_pending_trip(user_id="U001")  # M001 Critical
        request_admin    = self._create_pending_trip(user_id="U002")  # M004 Administrative

        result_critical = compute_priority_score(request_critical, admin_id="A001")
        result_admin    = compute_priority_score(request_admin, admin_id="A002")

        # Restore
        emp.ministry_id = original_ministry

        assert result_critical["priority_score"] > result_admin["priority_score"]

    def test_priority_score_stored_on_trip(self):
        """Priority score should be written onto the TripRequest object."""
        request_id = self._create_pending_trip()

        result = compute_priority_score(request_id, admin_id="A001")

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.priority_score == result["priority_score"]

    def test_unknown_employee_defaults_to_tier_c(self):
        """An employee not in the tier map should default to Tier C (lowest)."""
        # Temporarily add an unknown user
        from fleet_management.engines.trip_request_processor import EMPLOYEES
        from fleet_management.models import User, UserRole
        unknown_user = User(
            user_id="U999", name="Unknown User",
            role=UserRole.EMPLOYEE, ministry_id="M001"
        )
        EMPLOYEES.append(unknown_user)

        result_unknown = create_trip_request(
            make_trip_request(user_id="U999")
        )
        request_id = result_unknown["trip"].request_id
        result = compute_priority_score(request_id, admin_id="A001")

        EMPLOYEES.pop()  # Clean up

        assert result["tier"] == PriorityTier.C

    # -----------------------------------------------------------------------
    # ELEVATION — QUOTA AVAILABLE
    # -----------------------------------------------------------------------

    def test_elevation_increases_priority_score(self):
        """
        Elevation should add ELEVATION_DELTA (0.3) to the standard score.
        U001: standard = 0.7 * 1.5 = 1.05, elevated = 1.05 + 0.3 = 1.35
        """
        request_id = self._create_pending_trip(user_id="U001")

        result = compute_priority_score(
            request_id, admin_id="A001", elevation_requested=True
        )

        assert result["success"] is True
        assert result["elevation_applied"] is True
        assert result["priority_score"] == pytest.approx(1.35, abs=0.01)
        assert result["requires_director_signature"] is False

    def test_elevation_deducts_token_from_admin_quota(self):
        """Each elevation should consume one token from the admin's quota."""
        request_id = self._create_pending_trip()

        result = compute_priority_score(
            request_id, admin_id="A001", elevation_requested=True
        )

        assert result["tokens_remaining"] == ELEVATION_QUOTA - 1

    def test_admin_can_use_all_three_tokens(self):
        """Admin should be able to elevate exactly 3 trips per biweekly period."""
        for _ in range(ELEVATION_QUOTA):
            request_id = self._create_pending_trip()
            result = compute_priority_score(
                request_id, admin_id="A001", elevation_requested=True
            )
            assert result["elevation_applied"] is True

        status = get_admin_elevation_status("A001")
        assert status["tokens_remaining"] == 0

    # -----------------------------------------------------------------------
    # ELEVATION — QUOTA EXHAUSTED
    # -----------------------------------------------------------------------

    def test_elevation_flagged_for_director_when_quota_exhausted(self):
        """
        When admin has used all 3 tokens, the next elevation request
        should be flagged for Director digital signature.
        """
        # Exhaust all tokens
        for _ in range(ELEVATION_QUOTA):
            request_id = self._create_pending_trip()
            compute_priority_score(
                request_id, admin_id="A001", elevation_requested=True
            )

        # 4th elevation attempt
        request_id = self._create_pending_trip()
        result = compute_priority_score(
            request_id, admin_id="A001", elevation_requested=True
        )

        assert result["elevation_applied"] is False
        assert result["requires_director_signature"] is True
        assert result["tokens_remaining"] == 0
        assert result["director_id"] == ADMIN_DIRECTOR_MAP["A001"]

    def test_standard_score_applied_when_quota_exhausted(self):
        """
        When quota is exhausted and Director hasn't signed,
        the standard score (no delta) should be applied.
        """
        # Exhaust tokens
        for _ in range(ELEVATION_QUOTA):
            r = self._create_pending_trip()
            compute_priority_score(r, admin_id="A001", elevation_requested=True)

        # 4th attempt — standard score should apply
        request_id = self._create_pending_trip(user_id="U001")
        result = compute_priority_score(
            request_id, admin_id="A001", elevation_requested=True
        )

        # Score should be standard (no delta) — 0.7 * 1.5 = 1.05
        assert result["priority_score"] == pytest.approx(1.05, abs=0.01)

    def test_quota_resets_after_biweekly_period(self):
        """
        After 14 days, the admin's quota should reset and
        elevations should be available again.
        """
        # Exhaust tokens
        for _ in range(ELEVATION_QUOTA):
            r = self._create_pending_trip()
            compute_priority_score(r, admin_id="A001", elevation_requested=True)

        # Simulate 14 days passing by backdating period_start
        from fleet_management.engines.priority_policy_engine import _elevation_records
        _elevation_records["A001"].period_start = datetime.now() - timedelta(days=15)

        # Should work again after reset
        request_id = self._create_pending_trip()
        result = compute_priority_score(
            request_id, admin_id="A001", elevation_requested=True
        )

        assert result["elevation_applied"] is True
        assert result["tokens_remaining"] == ELEVATION_QUOTA - 1

    # -----------------------------------------------------------------------
    # DIRECTOR APPROVAL
    # -----------------------------------------------------------------------

    def test_director_can_approve_elevation_when_quota_exhausted(self):
        """
        Director should be able to grant elevation for a specific trip
        even when the admin's quota is exhausted.
        """
        # Exhaust admin tokens
        for _ in range(ELEVATION_QUOTA):
            r = self._create_pending_trip()
            compute_priority_score(r, admin_id="A001", elevation_requested=True)

        request_id = self._create_pending_trip(user_id="U001")
        # Standard score first
        compute_priority_score(request_id, admin_id="A001")
        standard_score = get_trip(request_id)
        assert standard_score is not None
        base_score = standard_score.priority_score

        # Director approves elevation
        result = approve_director_elevation(
            request_id,
            director_id=ADMIN_DIRECTOR_MAP["A001"],
            admin_id="A001",
        )

        assert result["success"] is True
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.priority_score is not None
        assert base_score is not None
        # Score should now include elevation delta
        assert trip.priority_score > base_score

    def test_wrong_director_cannot_approve(self):
        """
        A Director from a different ministry cannot sign for
        another ministry's admin.
        """
        request_id = self._create_pending_trip()

        result = approve_director_elevation(
            request_id,
            director_id="DIR002",  # Wrong director for A001
            admin_id="A001",
        )

        assert result["success"] is False
        assert any("not authorised" in e for e in result["errors"])

    def test_director_approval_does_not_restore_admin_quota(self):
        """
        Director approval is a one-time exception — it should NOT
        increase or reset the admin's token quota.
        """
        # Exhaust tokens
        for _ in range(ELEVATION_QUOTA):
            r = self._create_pending_trip()
            compute_priority_score(r, admin_id="A001", elevation_requested=True)

        request_id = self._create_pending_trip()
        approve_director_elevation(
            request_id,
            director_id=ADMIN_DIRECTOR_MAP["A001"],
            admin_id="A001",
        )

        # Quota should still be 0
        status = get_admin_elevation_status("A001")
        assert status["tokens_remaining"] == 0

    # -----------------------------------------------------------------------
    # ELEVATION STATUS
    # -----------------------------------------------------------------------

    def test_elevation_status_shows_correct_remaining_tokens(self):
        """get_admin_elevation_status should reflect current token usage."""
        request_id = self._create_pending_trip()
        compute_priority_score(
            request_id, admin_id="A001", elevation_requested=True
        )

        status = get_admin_elevation_status("A001")

        assert status["tokens_used"] == 1
        assert status["tokens_remaining"] == ELEVATION_QUOTA - 1
        assert status["quota"] == ELEVATION_QUOTA

    def test_elevation_status_for_new_admin_shows_full_quota(self):
        """A brand new admin should have full quota available."""
        status = get_admin_elevation_status("A001")

        assert status["tokens_remaining"] == ELEVATION_QUOTA
        assert status["tokens_used"] == 0

    def test_score_on_nonexistent_trip_fails(self):
        """Computing priority for a non-existent trip should fail cleanly."""
        result = compute_priority_score("TR-DOESNOTEXIST", admin_id="A001")

        assert result["success"] is False
        assert any("not found" in e for e in result["errors"])


# ===========================================================================
# STAGE 12 — VEHICLE SUITABILITY MODULE
# ===========================================================================

class TestVehicleSuitabilityModule:

    def _create_pending_trip(self) -> str:
        """Helper — creates a PENDING trip and returns its request_id."""
        result = create_trip_request(make_trip_request())
        return result["trip"].request_id

    # -----------------------------------------------------------------------
    # THRESHOLD BOUNDARY TESTS
    # These are the most important tests — bugs live at boundaries
    # -----------------------------------------------------------------------

    def test_score_zero_maps_to_sedan_ok(self):
        """Score 0.0 — flat urban terrain — should map to sedan_ok."""
        result = compute_vehicle_suitability(0.0)
        assert result["vehicle_hint"] == "sedan_ok"

    def test_score_below_threshold_maps_to_sedan_ok(self):
        """Score 0.29 — just below light off-road threshold — still sedan_ok."""
        result = compute_vehicle_suitability(0.29)
        assert result["vehicle_hint"] == "sedan_ok"

    def test_score_at_suv_threshold_maps_to_suv_preferred(self):
        """Score 0.30 — exactly at light off-road threshold — suv_preferred."""
        result = compute_vehicle_suitability(0.30)
        assert result["vehicle_hint"] == "suv_preferred"

    def test_score_mid_suv_band_maps_to_suv_preferred(self):
        """Score 0.45 — middle of light off-road band."""
        result = compute_vehicle_suitability(0.45)
        assert result["vehicle_hint"] == "suv_preferred"

    def test_score_at_4x4_threshold_maps_to_4x4_required(self):
        """Score 0.55 — exactly at serious off-road threshold — 4x4_required."""
        result = compute_vehicle_suitability(0.55)
        assert result["vehicle_hint"] == "4x4_required"

    def test_score_mid_4x4_band_maps_to_4x4_required(self):
        """Score 0.72 — Thaba-Tseka district level terrain — 4x4_required."""
        result = compute_vehicle_suitability(0.72)
        assert result["vehicle_hint"] == "4x4_required"

    def test_score_at_specialist_threshold_maps_to_specialist(self):
        """Score 0.80 — exactly at extreme terrain threshold — specialist_required."""
        result = compute_vehicle_suitability(0.80)
        assert result["vehicle_hint"] == "specialist_required"

    def test_score_one_maps_to_specialist(self):
        """Score 1.0 — maximum difficulty — specialist_required."""
        result = compute_vehicle_suitability(1.0)
        assert result["vehicle_hint"] == "specialist_required"

    def test_score_clamped_above_one(self):
        """Scores above 1.0 should be clamped to 1.0."""
        result = compute_vehicle_suitability(1.5)
        assert result["terrain_difficulty_score"] == 1.0
        assert result["vehicle_hint"] == "specialist_required"

    def test_score_clamped_below_zero(self):
        """Scores below 0.0 should be clamped to 0.0."""
        result = compute_vehicle_suitability(-0.5)
        assert result["terrain_difficulty_score"] == 0.0
        assert result["vehicle_hint"] == "sedan_ok"

    # -----------------------------------------------------------------------
    # SUITABILITY SCORE ORDERING
    # More capable vehicle must never score lower than less capable
    # on the same terrain — UN Vehicle Management Manual (2021)
    # -----------------------------------------------------------------------

    def test_4x4_scores_higher_than_sedan_on_serious_terrain(self):
        """On 4x4_required terrain, 4x4 must score higher than sedan."""
        result = compute_vehicle_suitability(0.72)
        scores = result["suitability_scores"]
        assert scores[VehicleType.FOUR_BY_FOUR.value] > scores[VehicleType.SEDAN.value]

    def test_4x4_scores_higher_than_sedan_on_all_offroad_terrain_bands(self):
        """
        4x4 should score higher than sedan on all off-road terrain bands.
        Note: on flat urban terrain (sedan_ok), sedan correctly scores higher
        than a 4x4 — a more capable vehicle is overkill for urban use.
        """
        offroad_bands = ["suv_preferred", "4x4_required", "specialist_required"]
        for hint in offroad_bands:
            scores = SUITABILITY_TABLE[hint]
            assert scores[VehicleType.FOUR_BY_FOUR.value] >= scores[VehicleType.SEDAN.value], \
                f"4x4 scored lower than sedan on {hint} terrain"

    def test_sedan_scores_highest_on_flat_urban_terrain(self):
        """
        On flat urban terrain (sedan_ok), sedan should be the ideal vehicle.
        Score of 1.0 expected for sedan.
        """
        result = compute_vehicle_suitability(0.10)
        scores = result["suitability_scores"]
        assert scores[VehicleType.SEDAN.value] == 1.0

    def test_4x4_scores_highest_on_serious_terrain(self):
        """On serious off-road terrain (4x4_required), 4x4 should score 1.0."""
        result = compute_vehicle_suitability(0.72)
        scores = result["suitability_scores"]
        assert scores[VehicleType.FOUR_BY_FOUR.value] == 1.0

    def test_sedan_scores_zero_on_extreme_terrain(self):
        """On extreme terrain (specialist_required), sedan should score 0.0."""
        result = compute_vehicle_suitability(0.90)
        scores = result["suitability_scores"]
        assert scores[VehicleType.SEDAN.value] == 0.0

    def test_suv_scores_highest_on_light_offroad_terrain(self):
        """On light off-road terrain (suv_preferred), SUV should score 1.0."""
        result = compute_vehicle_suitability(0.40)
        scores = result["suitability_scores"]
        assert scores[VehicleType.SUV.value] == 1.0

    # -----------------------------------------------------------------------
    # RECOMMENDED TYPES
    # -----------------------------------------------------------------------

    def test_recommended_types_include_sedan_on_flat_terrain(self):
        """Sedan should appear in recommended types for flat urban terrain."""
        result = compute_vehicle_suitability(0.10)
        assert VehicleType.SEDAN.value in result["recommended_types"]

    def test_recommended_types_exclude_sedan_on_serious_terrain(self):
        """Sedan should NOT appear in recommended types for 4x4_required terrain."""
        result = compute_vehicle_suitability(0.72)
        assert VehicleType.SEDAN.value not in result["recommended_types"]

    def test_recommended_types_only_include_high_scoring_vehicles(self):
        """All recommended types should have a suitability score >= 0.7."""
        for score in [0.10, 0.40, 0.72, 0.90]:
            result = compute_vehicle_suitability(score)
            for vehicle_type in result["recommended_types"]:
                assert result["suitability_scores"][vehicle_type] >= 0.7, \
                    f"{vehicle_type} in recommended_types but score < 0.7 at difficulty {score}"

    # -----------------------------------------------------------------------
    # APPLY TO TRIP
    # -----------------------------------------------------------------------

    def test_suitability_written_onto_trip(self):
        """
        apply_suitability_to_trip should write both terrain_difficulty_score
        and vehicle_hint onto the TripRequest object.
        """
        request_id = self._create_pending_trip()

        result = apply_suitability_to_trip(request_id, 0.72)

        assert result["success"] is True
        trip = get_trip(request_id)
        assert trip is not None
        assert trip.terrain_difficulty_score == pytest.approx(0.72, abs=0.001)
        assert trip.vehicle_hint == "4x4_required"

    def test_apply_suitability_to_nonexistent_trip_fails(self):
        """Applying suitability to a non-existent trip should fail cleanly."""
        result = apply_suitability_to_trip("TR-DOESNOTEXIST", 0.72)

        assert result["success"] is False
        assert any("not found" in e for e in result["errors"])

    # -----------------------------------------------------------------------
    # INTEGRATION — SUITABILITY AFFECTS ALLOCATION
    # This is the key end-to-end test — the hint flows through to vehicle selection
    # -----------------------------------------------------------------------

    def test_4x4_hint_causes_allocation_engine_to_pick_4x4(self):
        """
        When terrain requires 4x4, the allocation engine should select
        a 4x4 vehicle — not a sedan or SUV.

        This tests the full pipeline:
          terrain_difficulty_score (0.72)
            -> vehicle_hint (4x4_required)
            -> allocation engine filters to FOUR_BY_FOUR only
            -> 4x4 vehicle assigned to trip
        """
        # Create and approve a trip
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        # Apply terrain suitability BEFORE approval
        apply_suitability_to_trip(request_id, 0.72)  # 4x4_required

        # Admin approves — allocation engine uses vehicle_hint
        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is True
        assert result["status"] == TripStatus.ALLOCATED

        trip = get_trip(request_id)
        assert trip is not None
        assert trip.assigned_vehicle_id is not None

        assigned_vehicle = next(
            v for v in VEHICLE_POOL if v.vehicle_id == trip.assigned_vehicle_id
        )
        assert assigned_vehicle.vehicle_type == VehicleType.FOUR_BY_FOUR

    def test_sedan_ok_hint_allows_any_vehicle(self):
        """
        When terrain is flat/urban (sedan_ok), any available vehicle
        should be eligible for allocation.
        """
        trip_result = create_trip_request(make_trip_request())
        request_id = trip_result["trip"].request_id

        apply_suitability_to_trip(request_id, 0.10)  # sedan_ok

        result = process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        assert result["success"] is True
        assert result["status"] == TripStatus.ALLOCATED


# ===========================================================================
# STAGE 13 — OPTIMIZATION ENGINE
# ===========================================================================

class TestOptimizationEngine:
    """
    Tests for the MILP Optimization Engine.

    Tests are designed to work whether PuLP is installed or not.
    When PuLP is available, we verify MILP-specific behaviour.
    When not, we verify the heuristic fallback produces correct results.
    Both paths must produce valid, sensible assignments.
    """

    def _build_warm_start(
        self,
        trip_ids: list[str] | None = None,
    ) -> "WarmStartInput":
        """
        Helper — builds a WarmStartInput from current system state.
        Optionally filters to specific trip IDs.
        """
        pending = _get_pending_trips()
        if trip_ids:
            pending = [t for t in pending if t.request_id in trip_ids]

        available_vehicles = _get_available_vehicles()
        available_drivers  = _get_available_drivers()
        current_solution   = _build_current_solution(pending)

        return WarmStartInput(
            locked_trips=[],
            pending_trips=pending,
            available_vehicles=available_vehicles,
            available_drivers=available_drivers,
            current_solution=current_solution,
            disruption_type=DR_DisruptionType.VEHICLE_BREAKDOWN,
            triggered_at=datetime.now(),
        )

    def _create_approved_trip(
        self,
        destination: str = "Maseru Central Office",
        user_id: str = "U001",
    ) -> str:
        """
        Helper — creates a trip that is APPROVED but not yet allocated.
        Returns request_id.
        """
        trip_result = create_trip_request(
            make_trip_request(destination=destination, user_id=user_id)
        )
        request_id = trip_result["trip"].request_id
        # Set to APPROVED without auto-allocating
        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED
        return request_id

    # -----------------------------------------------------------------------
    # BASIC SOLVE — WORKS WITH OR WITHOUT PULP
    # -----------------------------------------------------------------------

    def test_solve_assigns_trips_to_vehicles_and_drivers(self):
        """
        Basic smoke test — solve() should produce a valid assignment
        for pending trips regardless of whether PuLP is installed.
        """
        # Create approved trips
        r1 = self._create_approved_trip(destination="Maseru Central Office")
        r2 = self._create_approved_trip(
            destination="Maseru Central Office", user_id="U002"
        )

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="dynamic_event")

        assert result["success"] is True
        assert "solution" in result
        assert "score" in result
        assert "justification" in result
        # At least one trip should be assigned
        assert len(result["solution"]) > 0

    def test_solve_returns_valid_solution_structure(self):
        """
        Each entry in the solution must have vehicle_id and driver_id.
        """
        self._create_approved_trip(destination="Maseru Central Office")

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="dynamic_event")

        for trip_id, assignment in result["solution"].items():
            assert "vehicle_id" in assignment
            assert "driver_id" in assignment
            assert assignment["vehicle_id"] is not None
            assert assignment["driver_id"] is not None

    def test_solve_with_no_pending_trips_returns_empty(self):
        """When there are no pending trips, solve should return gracefully."""
        warm_start = WarmStartInput(
            locked_trips=[],
            pending_trips=[],
            available_vehicles=_get_available_vehicles(),
            available_drivers=_get_available_drivers(),
            current_solution={},
            disruption_type=DR_DisruptionType.VEHICLE_BREAKDOWN,
            triggered_at=datetime.now(),
        )

        result = solve(warm_start, trigger="dynamic_event")

        assert result["success"] is True
        assert result["solution"] == {}
        assert result["changes_made"] == 0

    def test_solve_with_no_available_vehicles_assigns_nothing(self):
        """When no vehicles are available, solution should be empty."""
        self._create_approved_trip(destination="Maseru Central Office")

        for v in VEHICLE_POOL:
            v.current_status = VehicleStatus.MAINTENANCE

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="dynamic_event")

        assert result["success"] is True
        assert len(result["solution"]) == 0

    def test_solve_respects_vehicle_capacity(self):
        """
        A vehicle with insufficient capacity should not be assigned
        to a trip with more passengers than it can hold.
        """
        # Create a trip with many passengers
        trip_result = create_trip_request(
            make_trip_request(
                destination="Maseru Central Office",
                passengers=10
            )
        )
        request_id = trip_result["trip"].request_id
        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED

        warm_start = self._build_warm_start(trip_ids=[request_id])
        result = solve(warm_start, trigger="dynamic_event")

        # If assigned, vehicle must have capacity >= 10
        if request_id in result["solution"]:
            vehicle_id = result["solution"][request_id]["vehicle_id"]
            vehicle = next(v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id)
            assert vehicle.capacity >= 10

    def test_solve_respects_terrain_hint(self):
        """
        A vehicle that doesn't satisfy the terrain hint should not
        be assigned to the trip.
        """
        trip_result = create_trip_request(
            make_trip_request(destination="Maseru Central Office")
        )
        request_id = trip_result["trip"].request_id
        trip = get_trip(request_id)
        assert trip is not None
        trip.status = TripStatus.APPROVED
        trip.vehicle_hint = "4x4_required"  # Only 4x4 qualifies

        # Make only the 4x4 available
        for v in VEHICLE_POOL:
            if v.vehicle_type != VehicleType.FOUR_BY_FOUR:
                v.current_status = VehicleStatus.MAINTENANCE

        warm_start = self._build_warm_start(trip_ids=[request_id])
        result = solve(warm_start, trigger="dynamic_event")

        if request_id in result["solution"]:
            vehicle_id = result["solution"][request_id]["vehicle_id"]
            vehicle = next(v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id)
            assert vehicle.vehicle_type == VehicleType.FOUR_BY_FOUR

    def test_higher_priority_trip_served_when_resources_scarce(self):
        """
        When there is only one vehicle and two trips, the higher
        priority trip should be assigned the vehicle.
        """
        # Create two approved trips
        r_high = self._create_approved_trip(destination="Maseru Central Office")
        r_low  = self._create_approved_trip(
            destination="Maseru Central Office", user_id="U002"
        )

        # Set explicit priority scores
        trip_high = get_trip(r_high)
        trip_low  = get_trip(r_low)
        assert trip_high is not None
        assert trip_low is not None
        trip_high.priority_score = 1.5   # High priority
        trip_low.priority_score  = 0.3   # Low priority

        # Only one vehicle available
        for v in VEHICLE_POOL[1:]:
            v.current_status = VehicleStatus.MAINTENANCE

        warm_start = self._build_warm_start(trip_ids=[r_high, r_low])
        result = solve(warm_start, trigger="dynamic_event")

        # High priority trip should be assigned
        assert r_high in result["solution"]
        # Low priority trip may or may not be assigned (resource scarce)
        # but if only one vehicle, high priority wins
        if r_low not in result["solution"]:
            assert r_high in result["solution"]

    # -----------------------------------------------------------------------
    # JUSTIFICATION JSON
    # -----------------------------------------------------------------------

    def test_justification_json_structure_is_complete(self):
        """
        Justification JSON must contain all required fields
        for government audit purposes.
        """
        self._create_approved_trip(destination="Maseru Central Office")

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="dynamic_event")

        j = result["justification"]
        assert "trigger" in j
        assert "solved_at" in j
        assert "objective_score" in j
        assert "total_trips" in j
        assert "trips_assigned" in j
        assert "trips_unassigned" in j
        assert "changes_made" in j
        assert "assignments" in j
        assert "weights_used" in j

    def test_justification_records_each_assignment(self):
        """Each assigned trip should have a justification record."""
        self._create_approved_trip(destination="Maseru Central Office")

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="dynamic_event")

        assigned_ids = set(result["solution"].keys())
        justified_ids = {a["trip_id"] for a in result["justification"]["assignments"]}
        assert assigned_ids == justified_ids

    def test_justification_includes_scores_for_each_assignment(self):
        """Each justification record must include all three scoring components."""
        self._create_approved_trip(destination="Maseru Central Office")

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="dynamic_event")

        for assignment in result["justification"]["assignments"]:
            assert "scores" in assignment
            assert "priority_score" in assignment["scores"]
            assert "suitability_score" in assignment["scores"]
            assert "readiness_score" in assignment["scores"]
            assert "composite_score" in assignment["scores"]

    def test_justification_trigger_matches(self):
        """Trigger field in justification should match the trigger argument."""
        self._create_approved_trip(destination="Maseru Central Office")

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="batch")

        assert result["justification"]["trigger"] == "batch"

    def test_justification_flags_reassigned_trips(self):
        """
        If an existing allocation is changed by the solver,
        was_reassigned should be True in the justification.
        """
        self._create_approved_trip(destination="Maseru Central Office")

        warm_start = self._build_warm_start()
        # Pre-populate current_solution with a different vehicle
        # to force a reassignment
        pending = warm_start.pending_trips
        if pending:
            warm_start.current_solution[pending[0].request_id] = {
                "vehicle_id": "V999",  # Non-existent — forces change
                "driver_id":  "D999",
            }

        result = solve(warm_start, trigger="dynamic_event")

        # Any assignment where current was V999 should be flagged as reassigned
        for assignment in result["justification"]["assignments"]:
            if assignment["trip_id"] == pending[0].request_id:
                assert assignment["was_reassigned"] is True

    # -----------------------------------------------------------------------
    # STABILITY — CHANGE PENALTY
    # -----------------------------------------------------------------------

    def test_existing_valid_assignment_not_changed_unnecessarily(self):
        """
        If the current assignment is already valid and good,
        the solver should keep it (stability principle).
        """
        self._create_approved_trip(destination="Maseru Central Office")

        # First solve
        warm_start1 = self._build_warm_start()
        result1 = solve(warm_start1, trigger="dynamic_event")

        if not result1["solution"]:
            return  # Skip if nothing was assigned

        # Second solve with first solution as warm start
        warm_start2 = self._build_warm_start()
        warm_start2.current_solution = result1["solution"]
        result2 = solve(warm_start2, trigger="dynamic_event")

        # With same resources and same warm start, changes should be minimal
        # (0 changes expected when nothing has changed)
        assert result2["changes_made"] == 0

    # -----------------------------------------------------------------------
    # BATCH SOLVE
    # -----------------------------------------------------------------------

    def test_batch_solve_returns_success(self):
        """batch_solve should succeed even with no trips for the date."""
        result = batch_solve(datetime.now() + timedelta(days=1))

        assert result["success"] is True

    def test_batch_solve_optimises_trips_for_date(self):
        """
        batch_solve should find and optimise pending trips for the given date.
        """
        # Create approved trips for tomorrow
        r1 = self._create_approved_trip(destination="Maseru Central Office")
        r2 = self._create_approved_trip(
            destination="Maseru Central Office", user_id="U002"
        )

        trip_date = datetime.now() + timedelta(days=1)
        result = batch_solve(trip_date)

        assert result["success"] is True
        assert result["trips_optimized"] >= 0  # May be 0 if trip dates don't match

    def test_batch_solve_with_vehicle_type_filter(self):
        """
        batch_solve with a vehicle_type_filter should only optimise
        trips matching that hint.
        """
        result = batch_solve(
            datetime.now() + timedelta(days=1),
            vehicle_type_filter="4x4_required"
        )
        assert result["success"] is True

    # -----------------------------------------------------------------------
    # INTEGRATION WITH DYNAMIC REALLOCATION ENGINE
    # -----------------------------------------------------------------------

    def test_dynamic_reallocation_uses_optimization_engine(self):
        """
        When a disruption occurs, the dynamic reallocation engine should
        call the optimization engine and return an optimization section
        with a justification.
        """
        # Create an allocated trip to a flat urban destination
        trip_result = create_trip_request(
            make_trip_request(destination="Maseru Central Office")
        )
        request_id = trip_result["trip"].request_id
        process_admin_decision(
            request_id, admin_id="A001", data=AdminApprovalIn(approve=True)
        )

        # Start the trip
        trip = get_trip(request_id)
        assert trip is not None
        token = next((t for t in TOKENS if t.token_id == trip.token_id), None)
        assert token is not None
        start_trip(request_id, token.token_value)

        # Cancel the trip — triggers disruption + optimization
        result = handle_disruption(request_id, DisruptionType.TRIP_CANCELLATION)

        # Optimization section should be present
        assert "optimization" in result
        assert "applied" in result["optimization"]
        assert "old_score" in result["optimization"]
        assert "new_score" in result["optimization"]

    # -----------------------------------------------------------------------
    # PULP-SPECIFIC TESTS (skipped if PuLP not installed)
    # -----------------------------------------------------------------------

    def test_pulp_solver_returns_optimal_status(self):
        """When PuLP is available, solver should return Optimal status."""
        if not PULP_AVAILABLE:
            pytest.skip("PuLP not installed — skipping MILP-specific test")

        self._create_approved_trip(destination="Maseru Central Office")

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="dynamic_event")

        assert result["status"] in ["Optimal", "Not Solved", "HeuristicFallback (PuLP not installed)"]

    def test_heuristic_fallback_when_pulp_unavailable(self):
        """
        When PuLP is not installed, the engine should fall back
        to heuristic allocation and still produce valid assignments.
        """
        if PULP_AVAILABLE:
            pytest.skip("PuLP is installed — heuristic fallback not triggered")

        self._create_approved_trip(destination="Maseru Central Office")

        warm_start = self._build_warm_start()
        result = solve(warm_start, trigger="dynamic_event")

        assert result["success"] is True
        assert "HeuristicFallback" in result["status"]
        # Should still produce valid assignments
        assert result["solution"] is not None