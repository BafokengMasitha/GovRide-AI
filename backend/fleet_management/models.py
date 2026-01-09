from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

@dataclass
class Ministry:
    """
    Represents a government ministry that uses the system.
    """
    ministry_id: str
    name: str
    budget_code: str


@dataclass
class User:
    """
    Represents a system user (employee, driver, admin, etc.)
    """
    user_id: str
    name: str
    role: str  # ('employee', 'admin_manager', 'fleet_manager', 'driver', 'admin')
    ministry_id: str


@dataclass
class Vehicle:
    """
    Represents a vehicle in the fleet.
    """
    vehicle_id: str
    registration_number: str
    vehicle_type: str
    fuel_type: str
    current_status: str  # ('available', 'in_use', 'maintenance')
    acquisition_date: datetime


@dataclass
class TripRequest:
    """
    Represents a vehicle trip request made by a government employee.
    """
    request_id: str
    user_id: str
    pickup_location: str
    destination: str
    trip_date: datetime
    purpose: str
    passengers: int = 1
    status: str = "pending"
    assigned_driver: Optional[str] = None
    assigned_vehicle: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    approved_by_admin: Optional[str] = None
    recommended_by_fleet_manager: Optional[str] = None
    security_pin: Optional[str] = None
