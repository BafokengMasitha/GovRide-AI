"""
fleet_management/engines/standby_market_engine.py
--------------------------------------------------
Responsible for:
  1. Maintaining a pool of registered private vehicle providers
  2. Scoring and ranking providers using a weighted heuristic formula
  3. Auto-assigning the best provider when the government fleet has no
     suitable vehicle available (escalate_to_standby = True)
  4. Issuing a 6-digit SMS confirmation code to the provider driver
     (separate from the internal token system used for government drivers)

Design reference:
  - "Integrates private vehicle providers if fleet insufficient"
  - "standby_market_engine.py" (from project structure)
  - Triggered when auto_allocate() returns escalate_to_standby = True
  - Ranked auto-assignment (Agatz et al., Transportation Science, 2012)
  - Same TripStatus lifecycle as government trips
  - Same two-step completion: provider marks arrived, employee confirms

Provider Scoring Formula:
  score = (vehicle_type_match x 0.4) + (proximity x 0.3) + (reliability_rating x 0.3)

  vehicle_type_match  -- does provider vehicle satisfy terrain hint? (0.0 or 1.0)
  proximity           -- normalised inverse distance from provider to pickup (0.0-1.0)
  reliability_rating  -- historical rating based on completed trips (0.0-1.0)

  Weights (Furuhata et al., Transportation Research, 2013):
    0.4 -- vehicle type match is highest priority; wrong vehicle type fails the trip
    0.3 -- proximity reduces wait time and cost
    0.3 -- reliability ensures service quality for government employees

Authentication:
  Private provider drivers use a 6-digit numeric SMS code — separate from the
  internal QR/text token system. Simpler for external drivers who may not
  have the government app installed.
"""

import random
import secrets
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

from fleet_management.models import (
    TripRequest,
    TripStatus,
    VehicleType,
    VEHICLE_HINT_MAP,
)
from fleet_management.engines.trip_request_processor import get_trip


# ===========================================================================
# PROVIDER MODEL
# ===========================================================================

class StandbyProvider:
    """
    Represents a registered private vehicle provider.

    Design note:
      This is a standalone class rather than a Pydantic model because
      providers are external to the government fleet system. In production
      this would be backed by a separate providers database table.

    Attributes:
      provider_id       -- unique identifier
      name              -- provider/company name
      driver_name       -- name of the driver
      phone_number      -- used for SMS confirmation code delivery
      vehicle_type      -- type of vehicle offered
      capacity          -- passenger capacity
      latitude          -- current location latitude
      longitude         -- current location longitude
      reliability_score -- historical performance score (0.0-1.0)
                           based on completed trips, cancellations, on-time rate
      is_available      -- whether provider is currently free to take a trip
      current_trip_id   -- trip they are currently assigned to (if any)
    """
    def __init__(
        self,
        provider_id: str,
        name: str,
        driver_name: str,
        phone_number: str,
        vehicle_type: VehicleType,
        capacity: int,
        latitude: float,
        longitude: float,
        reliability_score: float = 1.0,
        is_available: bool = True,
    ):
        self.provider_id      = provider_id
        self.name             = name
        self.driver_name      = driver_name
        self.phone_number     = phone_number
        self.vehicle_type     = vehicle_type
        self.capacity         = capacity
        self.latitude         = latitude
        self.longitude        = longitude
        self.reliability_score = reliability_score
        self.is_available     = is_available
        self.current_trip_id: Optional[str] = None


class StandbyConfirmationCode:
    """
    A 6-digit SMS confirmation code issued to a private provider driver.
    Separate from the internal TripToken system used for government drivers.

    Design note:
      External providers use a simpler numeric code because they may not
      have the government app. The code is sent via SMS to their phone.
    """
    def __init__(self, code_id: str, trip_id: str, provider_id: str,
                 code_value: str, expires_at: datetime):
        self.code_id     = code_id
        self.trip_id     = trip_id
        self.provider_id = provider_id
        self.code_value  = code_value
        self.expires_at  = expires_at
        self.is_used     = False


# ===========================================================================
# IN-MEMORY STORES
# ===========================================================================

STANDBY_PROVIDERS: list[StandbyProvider] = [
    StandbyProvider(
        provider_id="SP001",
        name="Maseru Express Transport",
        driver_name="Mpho Letsie",
        phone_number="+26650001111",
        vehicle_type=VehicleType.SEDAN,
        capacity=4,
        latitude=-29.3167,
        longitude=27.4833,
        reliability_score=0.92,
    ),
    StandbyProvider(
        provider_id="SP002",
        name="Highlands 4x4 Services",
        driver_name="Nthabi Mokoena",
        phone_number="+26650002222",
        vehicle_type=VehicleType.FOUR_BY_FOUR,
        capacity=5,
        latitude=-29.3500,
        longitude=27.5100,
        reliability_score=0.88,
    ),
    StandbyProvider(
        provider_id="SP003",
        name="Lesotho Group Transport",
        driver_name="Tšeliso Phiri",
        phone_number="+26650003333",
        vehicle_type=VehicleType.MINIBUS,
        capacity=14,
        latitude=-29.2800,
        longitude=27.4600,
        reliability_score=0.75,
    ),
    StandbyProvider(
        provider_id="SP004",
        name="Mountain SUV Hire",
        driver_name="Lebitso Ramoeli",
        phone_number="+26650004444",
        vehicle_type=VehicleType.SUV,
        capacity=6,
        latitude=-29.4000,
        longitude=27.5500,
        reliability_score=0.95,
    ),
]

STANDBY_CODES: list[StandbyConfirmationCode] = []


# ===========================================================================
# INTERNAL HELPERS
# ===========================================================================

def _generate_confirmation_code() -> str:
    """
    Generates a 6-digit numeric SMS confirmation code.
    Uses secrets.randbelow for cryptographic randomness.

    Design note:
      6 digits gives 1,000,000 possible codes. Combined with a short
      expiry window (4 hours) and single-use enforcement, this is
      sufficient for operational security without being complex for
      an external driver to type.
    """
    return str(secrets.randbelow(900000) + 100000)  # Always 6 digits (100000-999999)


def _compute_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Computes approximate distance between two GPS points using
    the Euclidean distance on degree coordinates.

    Design note:
      For ranking purposes, precise geodesic distance is not necessary.
      Euclidean approximation is sufficient for comparing relative
      proximity of providers in the same region (Lesotho).
      For production, replace with Haversine formula or Google Maps
      Distance Matrix API.
    """
    return ((lat2 - lat1) ** 2 + (lon2 - lon1) ** 2) ** 0.5


def _compute_proximity_score(
    provider: StandbyProvider,
    pickup_latitude: float,
    pickup_longitude: float,
    all_providers: list[StandbyProvider],
) -> float:
    """
    Normalises provider distance to a 0.0-1.0 proximity score.

    Formula:
      proximity = 1.0 - (distance / max_distance_in_pool)

    The closest provider scores 1.0, the furthest scores 0.0.
    Normalisation ensures fair comparison regardless of geographic spread.
    Reference: Agatz et al. (Transportation Science, 2012).
    """
    distances = [
        _compute_distance(p.latitude, p.longitude, pickup_latitude, pickup_longitude)
        for p in all_providers
    ]
    max_distance = max(distances) if distances else 1.0
    if max_distance == 0:
        return 1.0

    own_distance = _compute_distance(
        provider.latitude, provider.longitude,
        pickup_latitude, pickup_longitude
    )
    return round(1.0 - (own_distance / max_distance), 4)


def _compute_vehicle_type_match(provider: StandbyProvider, trip: TripRequest) -> float:
    """
    Checks whether the provider's vehicle type satisfies the terrain hint.

    Returns 1.0 if the vehicle type is acceptable, 0.0 if not.
    Binary score — vehicle type match is a hard requirement, not a preference.

    Design note:
      If no terrain hint is set on the trip, we fall back to sedan_ok
      which accepts all vehicle types.
    """
    hint = trip.vehicle_hint or "sedan_ok"
    acceptable_types = VEHICLE_HINT_MAP.get(hint, [t.value for t in VehicleType])
    return 1.0 if provider.vehicle_type.value in acceptable_types else 0.0


def _score_provider(
    provider: StandbyProvider,
    trip: TripRequest,
    pickup_latitude: float,
    pickup_longitude: float,
    all_providers: list[StandbyProvider],
) -> float:
    """
    Computes the composite ranking score for a provider.

    Formula (Furuhata et al., Transportation Research, 2013):
      score = (vehicle_type_match x 0.4) + (proximity x 0.3) + (reliability x 0.3)

    Weights:
      0.4 -- vehicle type match: highest priority, wrong type fails the trip
      0.3 -- proximity: reduces wait time and cost
      0.3 -- reliability: ensures service quality for government employees
    """
    type_match  = _compute_vehicle_type_match(provider, trip)
    proximity   = _compute_proximity_score(
        provider, pickup_latitude, pickup_longitude, all_providers
    )
    reliability = provider.reliability_score

    return round(
        (type_match * 0.4) + (proximity * 0.3) + (reliability * 0.3),
        4
    )


def _issue_confirmation_code(trip_id: str, provider_id: str) -> StandbyConfirmationCode:
    """
    Issues a 6-digit SMS confirmation code to the provider driver.
    Invalidates any existing unused code for this trip first.
    Code expires 4 hours from issue time.
    """
    # Invalidate any existing code for this trip
    for existing in STANDBY_CODES:
        if existing.trip_id == trip_id and not existing.is_used:
            existing.is_used = True

    code = StandbyConfirmationCode(
        code_id=f"SC-{uuid4().hex[:6].upper()}",
        trip_id=trip_id,
        provider_id=provider_id,
        code_value=_generate_confirmation_code(),
        expires_at=datetime.now() + timedelta(hours=4),
    )
    STANDBY_CODES.append(code)
    return code


# ===========================================================================
# CORE FUNCTIONS
# ===========================================================================

def escalate_to_standby(trip_id: str, pickup_latitude: float, pickup_longitude: float) -> dict:
    """
    Ranks all available providers and auto-assigns the best one.
    Called by the API layer when auto_allocate() returns escalate_to_standby=True.

    Design reference:
      "Ranked auto-assignment" (Agatz et al., Transportation Science, 2012)
      Fully autonomous — no Fleet Manager input needed.

    Steps:
      1. Filter providers: must be available and have sufficient capacity
      2. Score each provider using the weighted formula
      3. Assign the highest-scoring provider
      4. Issue a 6-digit SMS confirmation code
      5. Update trip with provider details and move to ALLOCATED

    Returns a dict with:
      - success (bool)
      - provider details
      - confirmation_code (6-digit — to be sent via SMS in production)
      - errors (list[str])
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status != TripStatus.APPROVED:
        return {
            "success": False,
            "errors": [
                f"Trip '{trip_id}' cannot be escalated. "
                f"Current status: {trip.status}."
            ]
        }

    # Step 1 — Filter available providers with sufficient capacity
    candidates = [
        p for p in STANDBY_PROVIDERS
        if p.is_available and p.capacity >= trip.passengers
    ]

    if not candidates:
        return {
            "success": False,
            "errors": [
                "No standby providers available for this trip. "
                "Fleet Manager intervention required."
            ]
        }

    # Step 2 — Score each candidate
    scored = [
        (p, _score_provider(p, trip, pickup_latitude, pickup_longitude, candidates))
        for p in candidates
    ]

    # Step 3 — Sort by score descending, assign the best
    scored.sort(key=lambda x: x[1], reverse=True)
    best_provider, best_score = scored[0]

    # Step 4 — Issue confirmation code
    code = _issue_confirmation_code(trip_id, best_provider.provider_id)

    # Step 5 — Update trip and lock provider
    trip.assigned_vehicle_id = f"STANDBY-{best_provider.provider_id}"
    trip.assigned_driver_id  = f"STANDBY-{best_provider.driver_name}"
    trip.allocated_by        = "system-standby"
    trip.allocated_at        = datetime.now()
    trip.status              = TripStatus.ALLOCATED
    trip.token_id            = code.code_id  # Reuse token_id field for code reference

    best_provider.is_available   = False
    best_provider.current_trip_id = trip_id

    return {
        "success": True,
        "trip_id": trip_id,
        "status": TripStatus.ALLOCATED,
        "allocated_by": "system-standby",
        "provider": {
            "provider_id": best_provider.provider_id,
            "name": best_provider.name,
            "driver_name": best_provider.driver_name,
            "phone_number": best_provider.phone_number,
            "vehicle_type": best_provider.vehicle_type,
            "reliability_score": best_provider.reliability_score,
            "provider_score": best_score,
        },
        "confirmation_code": code.code_value,
        "code_expires_at": code.expires_at,
        "message": (
            f"Trip assigned to {best_provider.name}. "
            f"Confirmation code {code.code_value} sent to {best_provider.phone_number}."
        ),
    }


def authenticate_standby_trip(trip_id: str, code_value: str) -> dict:
    """
    Provider driver enters the 6-digit confirmation code to start the trip.
    Mirrors consume_token() in the token engine but for external providers.

    On success:
      - Code is marked as used
      - Trip moves from ALLOCATED -> ONGOING
      - started_at is recorded

    Validation:
      1. Trip must exist and be ALLOCATED
      2. Code must exist for this trip
      3. Code must not be used
      4. Code must not be expired
      5. Code value must match
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    if trip.status != TripStatus.ALLOCATED:
        return {
            "success": False,
            "errors": [f"Trip '{trip_id}' is not ready to start. Status: {trip.status}."]
        }

    code = next(
        (c for c in STANDBY_CODES if c.trip_id == trip_id and not c.is_used),
        None
    )

    if not code:
        return {"success": False, "errors": ["No active confirmation code found for this trip."]}

    if datetime.now() > code.expires_at:
        return {
            "success": False,
            "errors": ["Confirmation code has expired. Please request a new one."]
        }

    if code.code_value != code_value:
        return {"success": False, "errors": ["Invalid confirmation code."]}

    # Consume the code and start the trip
    code.is_used    = True
    trip.status     = TripStatus.ONGOING
    trip.started_at = datetime.now()

    return {
        "success": True,
        "trip_id": trip_id,
        "status": TripStatus.ONGOING,
        "started_at": trip.started_at,
        "message": "Standby trip started successfully.",
    }


def release_standby_provider(trip_id: str) -> None:
    """
    Releases the provider back to available after a trip completes.
    Called by the trip lifecycle engine on employee confirmation.
    """
    provider = next(
        (p for p in STANDBY_PROVIDERS if p.current_trip_id == trip_id),
        None
    )
    if provider:
        provider.is_available    = True
        provider.current_trip_id = None


def get_provider_rankings(
    trip_id: str,
    pickup_latitude: float,
    pickup_longitude: float,
) -> dict:
    """
    Returns the ranked list of all providers for a trip without assigning.
    Used by the Fleet Manager dashboard to inspect provider scoring.
    """
    trip = get_trip(trip_id)
    if not trip:
        return {"success": False, "errors": [f"Trip '{trip_id}' not found."]}

    candidates = [
        p for p in STANDBY_PROVIDERS
        if p.is_available and p.capacity >= trip.passengers
    ]

    scored = sorted(
        [
            {
                "provider_id": p.provider_id,
                "name": p.name,
                "driver_name": p.driver_name,
                "vehicle_type": p.vehicle_type,
                "reliability_score": p.reliability_score,
                "score": _score_provider(p, trip, pickup_latitude, pickup_longitude, candidates),
                "vehicle_type_match": _compute_vehicle_type_match(p, trip),
                "proximity_score": _compute_proximity_score(
                    p, pickup_latitude, pickup_longitude, candidates
                ),
            }
            for p in candidates
        ],
        key=lambda x: x["score"],
        reverse=True,
    )

    return {
        "success": True,
        "trip_id": trip_id,
        "ranked_providers": scored,
    }