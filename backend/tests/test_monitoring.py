from datetime import datetime
from fleet_management.monitoring import (
    generate_auth_token,
    driver_authenticate_trip,
    end_trip,
    TRIP_AUTH
)
from fleet_management.trip_request import TRIP_REQUESTS
from fleet_management.models import TripRequest

def setup_module(module):
    """Prepare a trip for authentication."""
    TRIP_REQUESTS.clear()
    TRIP_AUTH.clear()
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

def test_generate_auth_token_qr():
    """Employee generates a QR token."""
    response = generate_auth_token("TR003", mode="qr")
    assert response["mode"] == "qr"
    assert "qr_code_base64" in response
    assert response["token_validity_hours"] == 4

def test_driver_authenticate_trip_success():
    """Driver uses the employee's token to start the trip."""
    # Get the active token from memory
    token = TRIP_AUTH["TR003"]["token"]
    response = driver_authenticate_trip("TR003", token)
    assert "has started" in response
    assert TRIP_REQUESTS[0].status == "ongoing"

def test_end_trip():
    """Trip should be marked as completed."""
    response = end_trip("TR003")
    assert "completed" in response
    assert TRIP_REQUESTS[0].status == "completed"
