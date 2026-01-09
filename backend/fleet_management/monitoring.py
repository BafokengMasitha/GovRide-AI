#This code implements trip execution and authentication functionality for starting and ending trips.

from datetime import datetime
from .models import TripRequest
from .allocation import generate_security_pin
from .trip_request import TRIP_REQUESTS

def authenticate_trip(trip_id: str, employee_pin: str, driver_input_pin: str) -> str:
    """
    Trip can only start if employee and driver pins match.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == trip_id), None)
    if not trip:
        return f"Trip {trip_id} not found."

    correct_pin = generate_security_pin(trip_id)

    if employee_pin == correct_pin and driver_input_pin == correct_pin:
        trip.status = "ongoing"
        trip.start_time = datetime.now()
        return f"Trip {trip_id} has started at {trip.start_time}."
    else:
        return "Authentication failed. Trip cannot start."


def end_trip(trip_id: str) -> str:
    """
    Mark trip as completed and record end time.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == trip_id), None)
    if not trip or trip.status != "ongoing":
        return f"Trip {trip_id} is not ongoing."

    trip.status = "completed"
    trip.end_time = datetime.now()
    return f"Trip {trip_id} completed at {trip.end_time}."
