#This is the backend logic where there is Admin approval, Fleet manager confirmation and generation of PIN

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from .models import TripRequest, Vehicle, User
from .trip_request import TRIP_REQUESTS, VEHICLE_POOL
import random

# Mock roles for simplicity
ADMIN_MANAGERS = [
    User("A001", "Mampho Nthunya", "admin_manager", "M001"),
]

FLEET_MANAGERS = [
    User("F001", "Pheko Matela", "fleet_manager", "MFM001"),
]

# Mock drivers
DRIVERS = [
    User("D001", "Teboho Mohlomi", "driver", "MFM001"),
    User("D002", "Lineo Seeiso", "driver", "MFM001"),
]


def admin_approve_trip(request_id: str, approve: bool) -> str:
    """
    Admin Manager approves or rejects the trip based on trip details.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)
    if not trip:
        return f"Trip {request_id} not found."

    if approve:
        trip.status = "approved"
        return f"Trip {trip.request_id} approved by Admin Manager."
    else:
        trip.status = "rejected"
        return f"Trip {trip.request_id} rejected by Admin Manager."


def fleet_manager_confirm_trip(request_id: str, vehicle_id: Optional[str] = None, driver_id: Optional[str] = None):
    """
    Fleet Manager assigns final vehicle and driver after Admin approval.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)
    if not trip or trip.status != "approved":
        return f"Trip {request_id} not available for allocation."

    # Select vehicle
    vehicle = next((v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id), None) if vehicle_id else VEHICLE_POOL[0]

    # Select driver (rotate to maintain fairness)
    driver = next((d for d in DRIVERS if d.user_id == driver_id), None) if driver_id else random.choice(DRIVERS)

    # Mark trip as allocated
    trip.status = "allocated"
    allocation_info = {
        "trip_id": trip.request_id,
        "vehicle": vehicle.registration_number if vehicle else "None",
        "driver": driver.name if driver else "None",
        "security_pin": generate_security_pin(trip.request_id)
    }

    return allocation_info


def generate_security_pin(request_id: str) -> str:
    """
    Generates a unique 4-digit PIN for trip verification.
    """
    random.seed(request_id)
    pin = str(random.randint(1000, 9999))
    return pin
