from fleet_management.allocation import admin_approve_trip, fleet_manager_confirm_trip, generate_security_pin
from fleet_management.trip_request import TRIP_REQUESTS
from fleet_management.models import TripRequest
from datetime import datetime

def setup_module(module):
    """Create a dummy trip for allocation tests."""
    TRIP_REQUESTS.clear()
    trip = TripRequest(
        request_id="TR002",
        user_id="U001",
        pickup_location="Maseru",
        destination="Mafeteng",
        trip_date=datetime(2026, 1, 20),
        purpose="District inspection"
    )
    TRIP_REQUESTS.append(trip)

def test_admin_approve_trip():
    response = admin_approve_trip("TR002", approve=True)
    assert "approved" in response
    assert TRIP_REQUESTS[0].status == "approved"

def test_fleet_manager_confirm_trip():
    allocation_info = fleet_manager_confirm_trip("TR002", fleet_manager_id="F001")
    assert allocation_info["trip_id"] == "TR002"
    assert "security_pin" in allocation_info
    assert len(allocation_info["security_pin"]) == 4

def test_generate_security_pin_consistency():
    pin1 = generate_security_pin("TR002")
    pin2 = generate_security_pin("TR002")
    assert pin1 == pin2  # PIN should be deterministic
