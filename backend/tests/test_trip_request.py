# ----------------------------
# test_trip_request_.py
# ----------------------------
from datetime import datetime
import pytest
from fleet_management.trip_request import create_trip_request, recommend_vehicle, TRIP_REQUESTS
from fleet_management.models import TripRequest

def setup_module(module):
    """Clear previous trips before running tests."""
    TRIP_REQUESTS.clear()

def test_create_trip_request():
    trip = create_trip_request(
        user_id="U001",
        pickup="Maseru Central",
        destination="Thaba-Tseka",
        trip_date=datetime(2026, 1, 15),
        purpose="Official Meeting"
    )
    assert isinstance(trip, TripRequest)
    assert trip.user_id == "U001"
    assert trip.pickup_location == "Maseru Central"
    assert trip.destination == "Thaba-Tseka"
    assert trip.status == "pending"
    assert trip in TRIP_REQUESTS

def test_recommend_vehicle():
    trip = TRIP_REQUESTS[0]  # Use the existing trip
    vehicle = recommend_vehicle(trip)
    assert vehicle.registration_number is not None
    assert vehicle.vehicle_type in ["sedan", "4x4", "minibus"]


