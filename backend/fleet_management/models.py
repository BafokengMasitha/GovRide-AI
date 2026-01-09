#This file defines the core data structures for my backend services

from dataclasses import dataclass
from datetime import datetime

@dataclass
class Ministry:
    """
    Represents a government ministry that uses the system.
    Columns:
    - ministry_id: Unique ID for each ministry
    - name: Ministry name (e.g., "Ministry of Health")
    - budget_code: Used for billing purposes
    """
    ministry_id: str
    name: str
    budget_code: str


@dataclass
class User:
    """
    Represents a system user (employee, driver, admin, etc.)
    Columns:
    - user_id: Unique ID for each user
    - name: Full name
    - role: One of ('employee', 'admin_manager', 'fleet_manager', 'driver', 'admin')
    - ministry_id: Ministry the user belongs to (foreign key to Ministry)
    """
    user_id: str
    name: str
    role: str
    ministry_id: str


@dataclass
class Vehicle:
    """
    Represents a vehicle in the fleet.
    Columns:
    - vehicle_id: Unique vehicle identifier
    - registration_number: Vehicle’s license plate
    - vehicle_type: e.g., 'sedan', '4x4', 'minibus'
    - fuel_type: e.g., 'petrol', 'diesel'
    - current_status: e.g., 'available', 'in_use', 'maintenance'
    - acquisition_date: Date when vehicle was acquired
    """
    vehicle_id: str
    registration_number: str
    vehicle_type: str
    fuel_type: str
    current_status: str
    acquisition_date: datetime


@dataclass
class TripRequest:
    """
    Represents a vehicle trip request made by a government employee.
    Columns:
    - request_id: Unique trip request ID
    - user_id: Employee who made the request
    - pickup_location: Starting point
    - destination: Trip destination
    - trip_date: Scheduled date of the trip
    - purpose: Reason for the trip
    - passengers: Number of passengers
    - status: Current status ('pending', 'approved', 'rejected', 'completed')
    """
    request_id: str
    user_id: str
    pickup_location: str
    destination: str
    trip_date: datetime
    purpose: str
    passengers: int = 1
    status: str = "pending"
