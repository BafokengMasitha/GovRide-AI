
# ----------------------------
# test_allocation.py
# ----------------------------
from datetime import datetime
from fleet_management.allocation import admin_approve_trip, fleet_manager_confirm_trip, rerecommend_trip
from fleet_management.trip_request import TRIP_REQUESTS
from fleet_management.models import TripRequest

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
    assert "trip_token" in allocation_info
    token_info = allocation_info["trip_token"]
    assert isinstance(token_info, dict)
    assert token_info["mode"] in ["qr", "text"]
    assert token_info["token_validity_hours"] == 4

    if token_info["mode"] == "text":
        assert len(token_info["token"]) >= 6
    elif token_info["mode"] == "qr":
        assert "qr_code_base64" in token_info
        assert len(token_info["qr_code_base64"]) > 100  # QR should be big


def test_rerecommend_trip():
    response = rerecommend_trip("TR002", new_driver_id="D002")
    assert "rerecommended" in response
    assert TRIP_REQUESTS[0].assigned_driver == "Lineo Seeiso"
