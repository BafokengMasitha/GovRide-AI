from datetime import datetime
from typing import Optional
import random
from .models import TripRequest, User, Vehicle
from .trip_request import TRIP_REQUESTS, VEHICLE_POOL, EMPLOYEES

# Mock data for demonstration
ADMIN_MANAGERS = [
    User("A001", "Mampho Nthunya", "admin_manager", "M001"),
    User("A002", "Lerato Moeti", "admin_manager", "M002"),
]

FLEET_MANAGERS = [
    User("F001", "Pheko Matela", "fleet_manager", "MFM001"),
]

DRIVERS = [
    User("D001", "Teboho Mohlomi", "driver", "MFM001"),
    User("D002", "Lineo Seeiso", "driver", "MFM001"),
]


def get_admin_manager_for_employee(user_id: str) -> Optional[User]:
    """
    Finds the admin manager for the employee's ministry.
    """
    employee = next((u for u in EMPLOYEES if u.user_id == user_id), None)
    if not employee:
        return None
    return next((a for a in ADMIN_MANAGERS if a.ministry_id == employee.ministry_id), None)


def admin_approve_trip(request_id: str, approve: bool) -> str:
    """
    Admin Manager approves or rejects the trip based on trip details.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)
    if not trip:
        return f"Trip {request_id} not found."

    admin_manager = get_admin_manager_for_employee(trip.user_id)
    if not admin_manager:
        return "No Admin Manager found for employee’s ministry."

    if approve:
        trip.status = "approved"
        trip.approved_by_admin = admin_manager.name
        return f"Trip {trip.request_id} approved by {admin_manager.name}."
    else:
        trip.status = "rejected"
        return f"Trip {trip.request_id} rejected by {admin_manager.name}."


def fleet_manager_confirm_trip(request_id: str, vehicle_id: Optional[str] = None, driver_id: Optional[str] = None):
    """
    Fleet Manager confirms or modifies the system recommendation.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)
    if not trip or trip.status != "approved":
        return f"Trip {request_id} not available for allocation."

    # Choose or modify vehicle
    vehicle = next((v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id), None) if vehicle_id else VEHICLE_POOL[0]
    driver = next((d for d in DRIVERS if d.user_id == driver_id), None) if driver_id else random.choice(DRIVERS)

    trip.status = "allocated"
    trip.assigned_vehicle = vehicle.registration_number if vehicle else None
    trip.assigned_driver = driver.name if driver else None
    trip.recommended_by_fleet_manager = FLEET_MANAGERS[0].name
    trip.security_pin = generate_security_pin(trip.request_id)

    return {
        "trip_id": trip.request_id,
        "vehicle": trip.assigned_vehicle,
        "driver": trip.assigned_driver,
        "security_pin": trip.security_pin,
    }

def fleet_manager_confirm_trip(request_id: str, fleet_manager_id: str, vehicle_id: Optional[str] = None, driver_id: Optional[str] = None):
    """
    Fleet Manager confirms or modifies the system recommendation.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)
    if not trip or trip.status != "approved":
        return f"Trip {request_id} not available for allocation."

    fleet_manager = next((f for f in FLEET_MANAGERS if f.user_id == fleet_manager_id), None)
    if not fleet_manager:
        return f"Fleet Manager with ID {fleet_manager_id} not found."

    # Choose vehicle and driver (either from parameters or defaults)
    vehicle = next((v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id), None) if vehicle_id else VEHICLE_POOL[0]
    driver = next((d for d in DRIVERS if d.user_id == driver_id), None) if driver_id else random.choice(DRIVERS)

    # Update trip
    trip.status = "allocated"
    trip.assigned_vehicle = vehicle.registration_number if vehicle else None
    trip.assigned_driver = driver.name if driver else None
    trip.recommended_by_fleet_manager = fleet_manager.name
    trip.security_pin = generate_security_pin(trip.request_id)

    return {
        "trip_id": trip.request_id,
        "vehicle": trip.assigned_vehicle,
        "driver": trip.assigned_driver,
        "fleet_manager": fleet_manager.name,
        "security_pin": trip.security_pin,
    }


def rerecommend_trip(request_id: str, new_vehicle_id: Optional[str] = None, new_driver_id: Optional[str] = None):
    """
    Fleet Manager can re-recommend a new vehicle or driver after initial allocation.
    """
    trip = next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)
    if not trip:
        return f"Trip {request_id} not found."

    if new_vehicle_id:
        vehicle = next((v for v in VEHICLE_POOL if v.vehicle_id == new_vehicle_id), None)
        trip.assigned_vehicle = vehicle.registration_number if vehicle else trip.assigned_vehicle

    if new_driver_id:
        driver = next((d for d in DRIVERS if d.user_id == new_driver_id), None)
        trip.assigned_driver = driver.name if driver else trip.assigned_driver

    trip.recommended_by_fleet_manager = FLEET_MANAGERS[0].name
    return f"Trip {trip.request_id} rerecommended with updates: vehicle={trip.assigned_vehicle}, driver={trip.assigned_driver}."


def generate_security_pin(request_id: str) -> str:
    """
    Generates a unique 4-digit PIN for trip verification.
    """
    random.seed(request_id)
    return str(random.randint(1000, 9999))
