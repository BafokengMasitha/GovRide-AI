#This is the Trip Request Processor which collects trip requests from employees and gathers required information
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional
from .models import TripRequest, Vehicle, User

VEHICLE_POOL = [
    Vehicle("V001", "ABC-123", "sedan", "petrol", "available", datetime(2020, 5, 10)),
    Vehicle("V002", "XYZ-456", "4x4", "diesel", "available", datetime(2021, 7, 20)),
]

EMPLOYEES = [
    User("U001", "Thabo Mohapi", "employee", "M001"),
    User("U002", "Molupi Lekhanya", "employee", "M002"),
]

TRIP_REQUESTS: List[TripRequest] = []

def create_trip_request(user_id: str, pickup: str, destination: str, trip_date: datetime, purpose: str, passengers: int = 1) -> TripRequest:
    user = next((u for u in EMPLOYEES if u.user_id == user_id), None)
    if not user:
        raise ValueError(f"User {user_id} not found")

    request_id = f"TR{len(TRIP_REQUESTS)+1:03d}"
    trip = TripRequest(
        request_id=request_id,
        user_id=user_id,
        pickup_location=pickup,
        destination=destination,
        trip_date=trip_date,
        purpose=purpose,
        passengers=passengers,
        status="pending"
    )
    TRIP_REQUESTS.append(trip)
    print(f"Trip request {trip.request_id} created successfully for {user.name}")
    return trip

def recommend_vehicle(trip: TripRequest) -> Optional[Vehicle]:
    for vehicle in VEHICLE_POOL:
        if vehicle.current_status == "available":
            print(f"Recommended vehicle {vehicle.registration_number} ({vehicle.vehicle_type}) for trip {trip.request_id}")
            return vehicle
    print(f"No vehicles available for trip {trip.request_id}")
    return None
