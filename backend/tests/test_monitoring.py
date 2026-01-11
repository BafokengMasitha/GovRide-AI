from datetime import datetime
import pytest
from fleet_management.monitoring import authenticate_trip, end_trip
from fleet_management.allocation import generate_security_pin
from fleet_management.trip_request import TRIP_REQUESTS
from fleet_management.models import TripRequest

def setup_module(module):
    """Create a trip ready to start (allocated)."""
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

def test_authenticate_trip_success():
    correct_pin = generate_security_pin("TR003")
    response = authenticate_trip("TR003", correct_pin, correct_pin)
    assert "has started" in response
    assert TRIP_REQUESTS[0].status == "ongoing"

def test_end_trip():
    response = end_trip("TR003")
    assert "completed" in response
    assert TRIP_REQUESTS[0].status == "completed"
