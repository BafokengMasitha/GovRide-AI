"""
fleet_management/models.py
--------------------------
All Pydantic models for the Fleet Management Service.

Design principles:
  - Every model is a clean Pydantic BaseModel (no dataclasses)
  - Enums for all fixed-choice fields (no raw strings like "available"/"pending")
  - Optional fields have explicit defaults
  - Models are grouped by domain: Users, Vehicles, Trips, Tokens

PATCH 2026-04-23:
  - Added pickup_latitude/pickup_longitude/destination_latitude/destination_longitude
    to TripRequestIn and TripRequest so the employee can pick on a map.
  - District fields retained but now purely optional (backward-compat only).
    System is no longer Lesotho-district-locked.
"""

from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional
from enum import Enum


# ===========================================================================
# ENUMS
# ===========================================================================

class UserRole(str, Enum):
    EMPLOYEE         = "employee"
    HR_EMPLOYEE      = "hr_employee"
    ADMIN_MANAGER    = "admin_manager"
    FLEET_MANAGER    = "fleet_manager"
    DRIVER           = "driver"
    STANDBY_PROVIDER = "standby_provider"
    SYSTEM_ADMIN     = "system_admin"
    DIRECTOR = "director"


class EmployeeCategory(str, Enum):
    A = "A"
    B = "B"
    C = "C"


class VehicleType(str, Enum):
    SEDAN   = "sedan"
    SUV     = "suv"
    FOUR_BY_FOUR = "4x4"
    MINIBUS = "minibus"
    TRUCK   = "truck"


class FuelType(str, Enum):
    PETROL   = "petrol"
    DIESEL   = "diesel"
    HYBRID   = "hybrid"
    ELECTRIC = "electric"


class VehicleStatus(str, Enum):
    AVAILABLE   = "available"
    ON_TRIP     = "on_trip"
    MAINTENANCE = "maintenance"


class DriverStatus(str, Enum):
    AVAILABLE = "available"
    ON_TRIP   = "on_trip"
    OFF_DUTY  = "off_duty"
    SUSPENDED = "suspended"


class TripStatus(str, Enum):
    PENDING   = "pending"
    APPROVED  = "approved"
    REJECTED  = "rejected"
    ALLOCATED = "allocated"
    ONGOING   = "ongoing"
    ARRIVING  = "arriving"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class TokenMode(str, Enum):
    QR   = "qr"
    TEXT = "text"


VEHICLE_HINT_MAP: dict[str, list[str]] = {
    "sedan_ok":            ["sedan", "suv", "4x4", "minibus"],
    "suv_preferred":       ["suv", "4x4"],
    "4x4_required":        ["4x4"],
    "specialist_required": [],
}


# ===========================================================================
# DOMAIN MODELS
# ===========================================================================

class Ministry(BaseModel):
    ministry_id: str
    name: str


class User(BaseModel):
    user_id: str
    name: str
    role: UserRole
    ministry_id: Optional[str] = None
    category: Optional[EmployeeCategory] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    is_active: bool = True


class Vehicle(BaseModel):
    vehicle_id: str
    registration_number: str
    vehicle_type: VehicleType
    fuel_type: FuelType
    capacity: int
    current_status: VehicleStatus = VehicleStatus.AVAILABLE
    readiness_score: float = Field(default=1.0, ge=0.0, le=1.0)
    odometer_km: float = 0.0
    last_service_odometer_km: float = 0.0
    manufacture_date: Optional[datetime] = None
    last_service_date: Optional[datetime] = None
    location: Optional[str] = None
    current_latitude: Optional[float] = None
    current_longitude: Optional[float] = None
    is_deluxe: bool = False
    is_government: bool = True
    normal_fuel_usage_per_100km: Optional[float] = None
    service_interval_km: float = 10000.0
    enrolled_at: Optional[datetime] = None
    enrolled_by: Optional[str] = None
    notes: Optional[str] = None
    # Geographic-distribution metadata (small seed set, 2026-04-26)
    district: Optional[str] = None
    parking_lot_id: Optional[str] = None


class Driver(BaseModel):
    driver_id: str
    name: str
    license_number: str
    status: DriverStatus = DriverStatus.AVAILABLE
    hours_driven_this_period: float = 0.0
    hours_period_start: datetime = Field(default_factory=datetime.now)
    current_vehicle_id: Optional[str] = None
    location: Optional[str] = None
    phone: Optional[str] = None
    is_standby: bool = False
    vehicle_registration: Optional[str] = None
    vehicle_type: Optional[str] = None
    enrolled_at: Optional[datetime] = None
    enrolled_by: Optional[str] = None
    is_active: bool = True
    # ── Geographic-distribution metadata (added 2026-04-26 for the small
    # seed set). district + parking_lot_id let the fleet-manager UI group
    # drivers per district and let the allocation engine prefer drivers
    # whose home parking lot is closest to the trip pickup point.
    district: Optional[str] = None
    parking_lot_id: Optional[str] = None


class TripToken(BaseModel):
    token_id: str
    trip_id: str
    token_value: str
    mode: TokenMode = TokenMode.QR
    qr_code_base64: Optional[str] = None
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

    PATCH: Now carries explicit pickup/destination GPS coords. The text
    labels (pickup_location, destination) stay human-readable and are
    derived from reverse-geocoding when the employee picks on the map.
    """
    # Core identity
    request_id: str
    user_id: str

    # Trip details
    pickup_location: str
    destination: str

    # NEW — map-picked coordinates.
    # These are the authoritative location source. Text labels are human-facing.
    pickup_latitude:       Optional[float] = None
    pickup_longitude:      Optional[float] = None
    destination_latitude:  Optional[float] = None
    destination_longitude: Optional[float] = None

    trip_date: datetime
    purpose: str
    passengers: int = Field(default=1, ge=1)

    # Lifecycle status
    status: TripStatus = TripStatus.PENDING

    # Admin approval stage
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None

    # Allocation stage
    assigned_vehicle_id: Optional[str] = None
    assigned_driver_id: Optional[str] = None
    allocated_by: Optional[str] = None
    allocated_at: Optional[datetime] = None
    token_id: Optional[str] = None

    # Priority score
    priority_score: Optional[float] = None

    # Terrain metadata (injected by GIS service)
    terrain_difficulty_score: Optional[float] = None
    vehicle_hint: Optional[str] = None

    # Return trip
    is_return_trip: bool = False
    return_status:  Optional[str] = None

    # Deluxe vehicle tracking
    used_deluxe_vehicle: bool = False

    # Lifecycle timestamps
    created_at: datetime = Field(default_factory=datetime.now)
    started_at: Optional[datetime] = None
    arrived_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    # Live tracking
    gps_track: list[tuple[float, float]] = Field(default_factory=list)
    current_latitude: Optional[float] = None
    current_longitude: Optional[float] = None

    # Districts kept for backward-compat with existing seed data and billing.
    # Now optional — new trips submitted via map do not need them.
    pickup_district: Optional[str] = None
    destination_district: Optional[str] = None

    # Odometer readings
    start_km: Optional[float] = None
    end_km:   Optional[float] = None

    # Routine trip reference
    routine_trip_id: Optional[str] = None


# ===========================================================================
# REQUEST / RESPONSE SCHEMAS  (used by the API layer)
# ===========================================================================

class TripRequestIn(BaseModel):
    """
    Payload sent by an employee to create a new trip request.

    PATCH: pickup/destination coordinates are now the primary location input.
    Text labels are accepted too (used as display names). Districts are
    fully optional and no longer required.
    """
    user_id: str
    pickup_location: str
    destination: str

    # NEW — coords from map picker (primary input)
    pickup_latitude:       Optional[float] = None
    pickup_longitude:      Optional[float] = None
    destination_latitude:  Optional[float] = None
    destination_longitude: Optional[float] = None

    # Legacy optional district fields (backward compat only)
    pickup_district:       Optional[str] = None
    destination_district:  Optional[str] = None

    trip_date: datetime
    purpose: str
    passengers: int = 1
    is_return_trip: bool = False


class AdminApprovalIn(BaseModel):
    approve: bool
    rejection_reason: Optional[str] = None


class AllocationIn(BaseModel):
    fleet_manager_id: str
    vehicle_id: Optional[str] = None
    driver_id: Optional[str] = None


class ReAllocationIn(BaseModel):
    new_vehicle_id: Optional[str] = None
    new_driver_id: Optional[str] = None


class TokenRequestIn(BaseModel):
    trip_id: str
    mode: TokenMode = TokenMode.QR


class TripAuthIn(BaseModel):
    token_value: str
    start_km: Optional[float] = None


# ===========================================================================
# VEHICLE CRUD SCHEMAS — Fleet Manager operations
# ===========================================================================

class VehicleCreateIn(BaseModel):
    """Fleet Manager adds a new vehicle to the system."""
    registration_number: str
    vehicle_type: VehicleType
    fuel_type:    FuelType
    capacity:     int = Field(ge=1, le=50)
    odometer_km:  float = 0.0
    last_service_odometer_km: float = 0.0
    location:     Optional[str] = None
    manufacture_date:  Optional[datetime] = None
    last_service_date: Optional[datetime] = None
    is_deluxe:    bool = False
    normal_fuel_usage_per_100km: Optional[float] = None
    service_interval_km: float = 10000.0
    notes:        Optional[str] = None
    fleet_manager_id: Optional[str] = None


class VehicleUpdateIn(BaseModel):
    """Fleet Manager edits an existing vehicle. All fields optional — only
    provided fields are updated."""
    registration_number: Optional[str]  = None
    vehicle_type: Optional[VehicleType] = None
    fuel_type:    Optional[FuelType]    = None
    capacity:     Optional[int]         = None
    current_status: Optional[VehicleStatus] = None
    odometer_km:  Optional[float]       = None
    last_service_odometer_km: Optional[float] = None
    location:     Optional[str]         = None
    manufacture_date:  Optional[datetime] = None
    last_service_date: Optional[datetime] = None
    is_deluxe:    Optional[bool]        = None
    normal_fuel_usage_per_100km: Optional[float] = None
    service_interval_km: Optional[float]= None
    notes:        Optional[str]         = None
    fleet_manager_id: Optional[str]     = None


# ===========================================================================
# DISTRICT DATA — kept for billing backward-compat only.
# The live system no longer asks employees to choose a district.
# Historical billing records and routine-trip templates still reference them.
# ===========================================================================

DISTRICT_MASERU_KM: dict[str, int] = {
    "maseru": 0, "leribe": 90, "berea": 40, "mafeteng": 70,
    "mohale's hoek": 105, "quthing": 155, "qacha's nek": 190,
    "mokhotlong": 200, "thaba-tseka": 130, "butha-buthe": 110,
}

DISTRICT_AREA_KM2: dict[str, int] = {
    "maseru": 4279, "leribe": 2828, "berea": 2222, "mafeteng": 2119,
    "mohale's hoek": 3530, "quthing": 2346, "qacha's nek": 2349,
    "mokhotlong": 4075, "thaba-tseka": 4270, "butha-buthe": 1767,
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Great-circle distance between two GPS points, in km.
    Works anywhere on Earth — no district dependency.
    """
    from math import radians, sin, cos, asin, sqrt
    R = 6371.0  # mean Earth radius in km
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * R * asin(sqrt(a))


def estimate_trip_distance(
    pickup_district: str = "maseru",
    destination_district: str = "maseru",
    gps_distance_km: Optional[float] = None,
    odometer_distance_km: Optional[float] = None,
    pickup_lat: Optional[float] = None,
    pickup_lon: Optional[float] = None,
    dest_lat:   Optional[float] = None,
    dest_lon:   Optional[float] = None,
) -> dict:
    """
    Estimates trip distance using best available method:
      1. Odometer           (most accurate — measured)
      2. GPS track distance (measured along actual driven path)
      3. Great-circle between pickup and destination coords (map-picked)
      4. District centroid  (legacy fallback — used by historical rows only)
    """
    if odometer_distance_km and odometer_distance_km > 0:
        return {"distance_km": round(odometer_distance_km, 1), "method": "odometer"}
    if gps_distance_km and gps_distance_km > 0:
        return {"distance_km": round(gps_distance_km, 1), "method": "gps_track"}
    # Map-picked coords — great-circle estimate anywhere on Earth
    if (pickup_lat is not None and pickup_lon is not None
        and dest_lat is not None and dest_lon is not None):
        km = haversine_km(pickup_lat, pickup_lon, dest_lat, dest_lon)
        # Inflate by ~20% to account for roads not being straight lines
        return {"distance_km": round(max(km * 1.2, 1.0), 1), "method": "haversine"}
    # District fallback (legacy)
    pk = (pickup_district or "maseru").lower()
    dk = (destination_district or "maseru").lower()
    d1 = DISTRICT_MASERU_KM.get(pk, 50)
    d2 = DISTRICT_MASERU_KM.get(dk, 50)
    est = max(abs(d2 - d1), 10) if pk != dk else 15
    return {"distance_km": est, "method": "district_estimate"}
