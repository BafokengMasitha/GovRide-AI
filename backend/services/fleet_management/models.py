"""
fleet_management/models.py
--------------------------
All Pydantic models for the Fleet Management Service.

Design principles:
  - Every model is a clean Pydantic BaseModel (no dataclasses)
  - Enums for all fixed-choice fields (no raw strings like "available"/"pending")
  - Optional fields have explicit defaults
  - Models are grouped by domain: Users, Vehicles, Trips, Tokens
"""

from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional
from enum import Enum


# ===========================================================================
# ENUMS
# ===========================================================================

class UserRole(str, Enum):
    EMPLOYEE        = "employee"
    ADMIN_MANAGER   = "admin_manager"
    FLEET_MANAGER   = "fleet_manager"
    DRIVER          = "driver"


class VehicleType(str, Enum):
    SEDAN   = "sedan"
    SUV     = "suv"
    FOUR_BY_FOUR = "4x4"
    MINIBUS = "minibus"
    TRUCK   = "truck"


class FuelType(str, Enum):
    PETROL  = "petrol"
    DIESEL  = "diesel"
    HYBRID  = "hybrid"
    ELECTRIC = "electric"


class VehicleStatus(str, Enum):
    AVAILABLE   = "available"
    ON_TRIP     = "on_trip"
    MAINTENANCE = "maintenance"  # Vehicle is off-road — either in workshop or blocked by system


class DriverStatus(str, Enum):
    AVAILABLE   = "available"
    ON_TRIP     = "on_trip"
    OFF_DUTY    = "off_duty"
    SUSPENDED   = "suspended"    # Flagged by wellbeing engine


class TripStatus(str, Enum):
    PENDING     = "pending"      # Submitted by employee, awaiting admin approval
    APPROVED    = "approved"     # Admin Manager approved, awaiting fleet allocation
    REJECTED    = "rejected"     # Admin Manager rejected
    ALLOCATED   = "allocated"    # Vehicle & driver assigned, token issued
    ONGOING     = "ongoing"      # Trip authenticated and started
    ARRIVING    = "arriving"     # Driver marked arrived, awaiting employee confirmation
    COMPLETED   = "completed"    # Employee confirmed receipt — trip fully closed
    CANCELLED   = "cancelled"    # Cancelled after allocation


class TokenMode(str, Enum):
    QR      = "qr"
    TEXT    = "text"


# ===========================================================================
# VEHICLE HINT MAP
# Translates GIS terrain hint into acceptable vehicle types.
# Lives here so both the allocation engine and standby market engine
# can import it without circular dependency.
#
# Design reference:
#   "GIS returns vehicle_hint -> Allocation Engine uses it to filter vehicles"
#
#   sedan_ok           -> flat/urban terrain, any vehicle works
#   suv_preferred      -> hilly terrain, light off-road capability needed
#   4x4_required       -> serious terrain, only a 4x4 qualifies
#   specialist_required -> no standard vehicle qualifies, escalate to standby
# ===========================================================================

VEHICLE_HINT_MAP: dict[str, list[str]] = {
    "sedan_ok":            ["sedan", "suv", "4x4", "minibus"],
    "suv_preferred":       ["suv", "4x4"],
    "4x4_required":        ["4x4"],
    "specialist_required": [],
}


# ===========================================================================
# DOMAIN MODELS
# ===========================================================================

# ---------------------------------------------------------------------------
# Ministry
# ---------------------------------------------------------------------------

class Ministry(BaseModel):
    """A government ministry that owns employees and has a fleet manager."""
    ministry_id: str
    name: str


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

class User(BaseModel):
    """
    Represents any system user.
    Role determines what actions they can perform.
    ministry_id links employees and admin managers to their ministry.
    """
    user_id: str
    name: str
    role: UserRole
    ministry_id: Optional[str] = None   # Not required for fleet managers / drivers


# ---------------------------------------------------------------------------
# Vehicles
# ---------------------------------------------------------------------------

class Vehicle(BaseModel):
    """
    A government fleet vehicle.
    readiness_score is computed by the Driver/Vehicle State Manager (0.0 - 1.0)
    using the formula: (mileage_factor x 0.5) + (age_factor x 0.2) + (service_factor x 0.3)
    Reference: Jardine et al. (Maintenance, Replacement and Reliability, 2006)
    """
    vehicle_id: str
    registration_number: str
    vehicle_type: VehicleType
    fuel_type: FuelType
    capacity: int                                    # Passenger capacity (excluding driver)
    current_status: VehicleStatus = VehicleStatus.AVAILABLE
    readiness_score: float = Field(default=1.0, ge=0.0, le=1.0)
    odometer_km: float = 0.0                         # Current total odometer reading
    last_service_odometer_km: float = 0.0            # Odometer at last service — used for mileage factor
    manufacture_date: Optional[datetime] = None      # Used for accurate age factor calculation
    last_service_date: Optional[datetime] = None     # Used for service recency factor
    location: Optional[str] = None                   # Last known location label


# ---------------------------------------------------------------------------
# Drivers
# ---------------------------------------------------------------------------

class Driver(BaseModel):
    """
    A fleet driver.
    hours_driven_this_period tracks accumulated hours in the current 14-day
    biweekly window. Resets automatically every 14 days.
    Reference: EU Drivers Hours Regulation (EC) No 561/2006 — max 60hrs/14 days.
    """
    driver_id: str
    name: str
    license_number: str
    status: DriverStatus = DriverStatus.AVAILABLE
    hours_driven_this_period: float = 0.0            # Biweekly accumulator (resets every 14 days)
    hours_period_start: datetime = Field(            # Start of the current 14-day period
        default_factory=datetime.now
    )
    current_vehicle_id: Optional[str] = None
    location: Optional[str] = None


# ---------------------------------------------------------------------------
# Trip Token
# ---------------------------------------------------------------------------

class TripToken(BaseModel):
    """
    Secure authentication token issued after trip allocation.
    Given to the employee; the driver scans/enters it to start the trip.
    """
    token_id: str
    trip_id: str
    token_value: str
    mode: TokenMode = TokenMode.QR
    qr_code_base64: Optional[str] = None  # Populated when mode = QR
    issued_at: datetime = Field(default_factory=datetime.now)
    expires_at: datetime
    is_used: bool = False


# ---------------------------------------------------------------------------
# Trip Request
# ---------------------------------------------------------------------------

class TripRequest(BaseModel):
    """
    The central object in Fleet Management.
    Moves through a status lifecycle from PENDING → COMPLETED.

    Fields are populated progressively as the trip moves through stages:
      - Created with: request_id, user_id, pickup, destination, date, purpose, passengers
      - After admin approval: approved_by, approved_at
      - After allocation: assigned_vehicle_id, assigned_driver_id, token_id, allocated_at
      - After trip start: started_at
      - After trip end: completed_at
    """
    # Core identity
    request_id: str
    user_id: str                            # The employee who requested the trip

    # Trip details
    pickup_location: str
    destination: str
    trip_date: datetime
    purpose: str
    passengers: int = Field(default=1, ge=1)

    # Lifecycle status
    status: TripStatus = TripStatus.PENDING

    # Admin approval stage
    approved_by: Optional[str] = None      # User ID of the admin manager
    approved_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None

    # Allocation stage
    assigned_vehicle_id: Optional[str] = None
    assigned_driver_id: Optional[str] = None
    allocated_by: Optional[str] = None     # Fleet manager user ID
    allocated_at: Optional[datetime] = None
    token_id: Optional[str] = None         # Links to TripToken

    # Priority score (computed by Priority & Policy Engine)
    # P_i = base_tier_score * ministry_multiplier [+ elevation_delta]
    priority_score: Optional[float] = None

    # Terrain metadata (injected by GIS service)
    terrain_difficulty_score: Optional[float] = None
    vehicle_hint: Optional[str] = None     # e.g. "4x4_required"

    # Lifecycle timestamps
    created_at: datetime = Field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    arrived_at: Optional[datetime] = None    # Driver marked arrived
    completed_at: Optional[datetime] = None  # Employee confirmed receipt

    # Live tracking — GPS coordinates updated during ONGOING trips
    # Stored as a list of (latitude, longitude) tuples
    gps_track: list[tuple[float, float]] = Field(default_factory=list)
    current_latitude: Optional[float] = None
    current_longitude: Optional[float] = None


# ===========================================================================
# REQUEST / RESPONSE SCHEMAS  (used by the API layer)
# ===========================================================================

class TripRequestIn(BaseModel):
    """Payload sent by an employee to create a new trip request."""
    user_id: str
    pickup_location: str
    destination: str
    trip_date: datetime
    purpose: str
    passengers: int = 1


class AdminApprovalIn(BaseModel):
    """Payload sent by an Admin Manager to approve or reject a trip."""
    approve: bool
    rejection_reason: Optional[str] = None  # Required if approve=False


class AllocationIn(BaseModel):
    """
    Payload sent by a Fleet Manager to confirm vehicle/driver allocation.
    If vehicle_id or driver_id are omitted, the system uses its recommendation.
    """
    fleet_manager_id: str
    vehicle_id: Optional[str] = None
    driver_id: Optional[str] = None


class ReAllocationIn(BaseModel):
    """Payload to manually override vehicle or driver after initial allocation."""
    new_vehicle_id: Optional[str] = None
    new_driver_id: Optional[str] = None


class TokenRequestIn(BaseModel):
    """Employee requests a token (QR or text) after allocation."""
    trip_id: str
    mode: TokenMode = TokenMode.QR


class TripAuthIn(BaseModel):
    """Driver submits the token value to authenticate and start the trip."""
    token_value: str