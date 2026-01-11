
# ----------------------------
# test_monitoring.py
# ----------------------------
from datetime import datetime
from fleet_management.monitoring import (
    generate_trip_token,
    driver_authenticate_trip,
    end_trip
)
from fleet_management.trip_request import TRIP_REQUESTS
from fleet_management.models import TripRequest

def setup_module(module):
    """Prepare a trip for authentication."""
    TRIP_REQUESTS.clear()
    trip = TripRequest(
        request_id="TR003",
        user_id="U001",
        pickup_location="Maseru",
        destination="Leribe",
        trip_date=datetime(2026, 1, 25),
        purpose="Official visit",
        status="allocated"
    )
    TRIP_REQUESTS.append(trip)

def test_generate_trip_token_qr():
    """Employee generates a QR token."""
    response = generate_trip_token("TR003", mode="qr")
    assert response["mode"] == "qr"
    assert "qr_code_base64" in response
    assert response["token_validity_hours"] == 4
    assert hasattr(TRIP_REQUESTS[0], "token") and TRIP_REQUESTS[0].token is not None

def test_driver_authenticate_trip_success():
    """Driver uses the employee's token to start the trip."""
    trip = TRIP_REQUESTS[0]
    token = trip.token
    response = driver_authenticate_trip("TR003", token)
    assert "has started" in response
    assert trip.status == "ongoing"

def test_end_trip():
    """Trip should be marked as completed."""
    response = end_trip("TR003")
    assert "completed" in response
    assert TRIP_REQUESTS[0].status == "completed"
