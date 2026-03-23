from datetime import datetime
from typing import Optional
import random
from .models import TripRequest, User, Vehicle
from .engines.trip_request_processor import TRIP_REQUESTS, VEHICLE_POOL, EMPLOYEES
from .monitoring import generate_trip_token  # <-- Use token for trip auth

# ----------------------------
# Mock Data
# ----------------------------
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

# ----------------------------
# Admin logic
# ----------------------------
def get_admin_manager_for_employee(user_id: str) -> Optional[User]:
    """Finds the admin manager for the employee's ministry."""
    employee = next((u for u in EMPLOYEES if u.user_id == user_id), None)
    if not employee:
        return None
    return next((a for a in ADMIN_MANAGERS if a.ministry_id == employee.ministry_id), None)


def admin_approve_trip(request_id: str, approve: bool) -> str:
    """Admin Manager approves or rejects the trip."""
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


# ----------------------------
# Fleet Manager Allocation
# ----------------------------
def fleet_manager_confirm_trip(request_id: str, fleet_manager_id: str,
                               vehicle_id: Optional[str] = None, driver_id: Optional[str] = None):
    """Fleet Manager confirms or modifies the system recommendation."""
    trip = next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)
    if not trip or trip.status != "approved":
        return f"Trip {request_id} not available for allocation."

    fleet_manager = next((f for f in FLEET_MANAGERS if f.user_id == fleet_manager_id), None)
    if not fleet_manager:
        return f"Fleet Manager with ID {fleet_manager_id} not found."

    vehicle = next((v for v in VEHICLE_POOL if v.vehicle_id == vehicle_id), None) if vehicle_id else VEHICLE_POOL[0]
    driver = next((d for d in DRIVERS if d.user_id == driver_id), None) if driver_id else random.choice(DRIVERS)

    trip.status = "allocated"
    trip.assigned_vehicle = vehicle.registration_number if vehicle else None
    trip.assigned_driver = driver.name if driver else None
    trip.recommended_by_fleet_manager = fleet_manager.name
    # Generate token for employee to share with driver
    trip.token = generate_trip_token(trip.request_id)

    return {
        "trip_id": trip.request_id,
        "vehicle": trip.assigned_vehicle,
        "driver": trip.assigned_driver,
        "fleet_manager": fleet_manager.name,
        "trip_token": trip.token,  # <- use this instead of old PIN
    }


def rerecommend_trip(request_id: str, new_vehicle_id: Optional[str] = None, new_driver_id: Optional[str] = None):
    """Fleet Manager manually re-recommends vehicle/driver."""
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


def auto_rerecommend_trip(request_id: str):
    """System automatically re-runs recommendation for vehicle/driver."""
    from .engines.trip_request_processor import recommend_vehicle

    trip = next((t for t in TRIP_REQUESTS if t.request_id == request_id), None)
    if not trip:
        return f"Trip {request_id} not found."

    if trip.status not in ["approved", "allocated"]:
        return f"Trip {trip.request_id} cannot be auto re-recommended in its current state ({trip.status})."

    # Automatically pick a vehicle
    new_vehicle = recommend_vehicle(trip)
    trip.assigned_vehicle = new_vehicle.registration_number
    trip.recommended_by_fleet_manager = FLEET_MANAGERS[0].name

    return f"System automatically re-recommended vehicle {new_vehicle.registration_number} for trip {trip.request_id}."
