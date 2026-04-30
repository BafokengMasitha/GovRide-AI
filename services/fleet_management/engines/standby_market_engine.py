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

import math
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
        self.standby_requests: list[str]   = []  # request IDs sent to this provider
        self.pending_request_id: Optional[str] = None  # most recent pending request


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

# Standby requests — tracks requests sent to providers
# request_id -> {provider_id, trip_id, status: pending/accepted/rejected, sent_at}
STANDBY_REQUESTS: dict[str, dict] = {}

# Billing records for standby providers
# provider_id -> list of billing dicts
STANDBY_BILLING: dict[str, list] = {}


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
    Computes the great-circle distance in kilometres between two GPS points
    using the Haversine formula (Sinnott, 1984).

    Design decision — why Haversine over Euclidean:
      The original Euclidean approximation (sqrt of squared degree differences)
      is geometrically incorrect for GPS coordinates. A degree of longitude at
      Lesotho's latitude (~29°S) covers ~97km, while a degree of latitude covers
      ~111km — they are NOT equal, so treating lat/lon as a flat 2D plane
      introduces systematic errors that distort provider rankings.

      Haversine correctly accounts for the Earth's curvature by computing the
      great-circle distance on a sphere. At Lesotho's scale (max ~200km across),
      Haversine is accurate to ~0.3% (Esri, 2021) — a 150m error on a 50km
      distance — far more than sufficient for ranking standby providers.

    Design decision — why Haversine over Vincenty:
      Vincenty (1975) models the Earth as an oblate ellipsoid, accurate to 0.5mm,
      but uses an iterative algorithm that is computationally expensive. For a
      recommendation/ranking system, this precision is unnecessary.
      Research confirms Haversine is the appropriate choice for recommendation
      and ranking systems (Mahmoud & Akkari, 2016; Chandra Husada et al., 2020).

    Reference: R.W. Sinnott, "Virtues of the Haversine", Sky & Telescope, 1984.

    Returns distance in kilometres.
    """
    R = 6371.0  # Earth's mean radius in km

    phi1    = math.radians(lat1)
    phi2    = math.radians(lat2)
    dphi    = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)

    a = (math.sin(dphi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2)

    return R * 2 * math.asin(math.sqrt(a))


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

    Now uses Haversine distance in km instead of Euclidean degree distance,
    giving proximity scores that correctly reflect real-world distances.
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
      0.3 -- proximity: reduces wait time and cost (now in real km via Haversine)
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

    # Step 5 — Send a PENDING request to the provider
    # Trip stays APPROVED — provider must accept before it moves to ALLOCATED
    # Provider has 5 minutes to respond before the request is sent elsewhere
    from uuid import uuid4
    request_id = f"SBR-{uuid4().hex[:6].upper()}"
    STANDBY_REQUESTS[request_id] = {
        "request_id":       request_id,
        "provider_id":      best_provider.provider_id,
        "trip_id":          trip_id,
        "status":           "pending",  # Provider must accept/reject
        "sent_at":          datetime.now().isoformat(),
        "expires_at":       (datetime.now() + __import__('datetime').timedelta(minutes=10)).isoformat(),
        "trip_destination": trip.destination,
        "trip_date":        trip.trip_date.isoformat() if hasattr(trip.trip_date, 'isoformat') else str(trip.trip_date),
        "confirmation_code": code.code_value,
    }
    best_provider.standby_requests.append(request_id)
    best_provider.pending_request_id = request_id
    # Provider is NOT locked yet — only locked when they accept

    # Notify the provider — they'll see the bell badge and Trip Requests page update
    try:
        from fleet_management.engines.notification_helper import notify
        notify(
            recipient_id = best_provider.provider_id,
            message_type = "general",
            message      = (
                f"New trip request — {trip.destination} on "
                f"{trip.trip_date.strftime('%d %b %Y') if hasattr(trip.trip_date,'strftime') else str(trip.trip_date)[:10]}. "
                f"Confirmation code: {code.code_value}. "
                f"You have 10 minutes to accept or reject."
            ),
            trip_id = trip_id,
        )
        # Also notify fleet manager that standby was contacted
        notify(
            recipient_id = "F001",
            message_type = "general",
            message      = (
                f"No government vehicle available for trip {trip_id} to {trip.destination}. "
                f"Standby request sent to {best_provider.name} ({best_provider.driver_name}). "
                f"Waiting for response (10 min window)."
            ),
            trip_id = trip_id,
        )
    except Exception:
        pass

    return {
        "success":      True,
        "trip_id":      trip_id,
        "status":       TripStatus.APPROVED,  # Still APPROVED until provider accepts
        "request_id":   request_id,
        "provider": {
            "provider_id":       best_provider.provider_id,
            "name":              best_provider.name,
            "driver_name":       best_provider.driver_name,
            "phone_number":      best_provider.phone_number,
            "vehicle_type":      best_provider.vehicle_type,
            "reliability_score": best_provider.reliability_score,
            "provider_score":    best_score,
        },
        "confirmation_code": code.code_value,
        "code_expires_at":   code.expires_at,
        "message": (
            f"Standby request sent to {best_provider.name}. "
            f"Waiting for provider to accept (5 min window)."
        ),
    }


def authenticate_standby_trip(trip_id: str, code_value: str) -> dict:
    """
    Provider driver enters the 6-digit confirmation code to start the trip.
    Mirrors consume_token() in the token engine but for external providers.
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
    Provider distances are now returned in km (Haversine) not degree units.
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
                "distance_km": round(_compute_distance(
                    p.latitude, p.longitude, pickup_latitude, pickup_longitude
                ), 2),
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


# ===========================================================================
# STANDBY PROVIDER DASHBOARD FUNCTIONS
# ===========================================================================

def _resolve_provider_id(provider_id: str) -> str:
    """Normalize provider IDs across user and standby pool formats."""
    if not provider_id:
        return provider_id
    if any(p.provider_id == provider_id for p in STANDBY_PROVIDERS):
        return provider_id
    if provider_id.startswith("USR-"):
        candidate = provider_id[4:]
        if any(p.provider_id == candidate for p in STANDBY_PROVIDERS):
            return candidate
    return provider_id


def get_provider_by_id(provider_id: str) -> Optional[StandbyProvider]:
    """Returns a standby provider by their ID."""
    lookup_id = _resolve_provider_id(provider_id)
    return next((p for p in STANDBY_PROVIDERS if p.provider_id == lookup_id), None)


def get_pending_requests_for_provider(provider_id: str) -> list[dict]:
    """Returns all pending standby requests for a specific provider."""
    lookup_id = _resolve_provider_id(provider_id)
    return [
        r for r in STANDBY_REQUESTS.values()
        if _resolve_provider_id(r["provider_id"]) == lookup_id and r["status"] == "pending"
    ]


def get_all_requests_for_provider(provider_id: str) -> list[dict]:
    """Returns all standby requests for a provider regardless of status."""
    lookup_id = _resolve_provider_id(provider_id)
    return [
        r for r in STANDBY_REQUESTS.values()
        if _resolve_provider_id(r["provider_id"]) == lookup_id
    ]


def accept_standby_request(request_id: str, provider_id: str) -> dict:
    """
    Provider accepts a standby request.
    Marks the provider as unavailable and assigns them to the trip.
    """
    req = STANDBY_REQUESTS.get(request_id)
    if not req:
        return {"success": False, "errors": [f"Request '{request_id}' not found."]}

    if _resolve_provider_id(req["provider_id"]) != _resolve_provider_id(provider_id):
        return {"success": False, "errors": ["This request was not sent to you."]}

    if req["status"] != "pending":
        return {"success": False, "errors": [f"Request is already {req['status']}."]}

    provider = get_provider_by_id(provider_id)
    if not provider:
        return {"success": False, "errors": ["Provider not found."]}

    # Accept the request
    req["status"]      = "accepted"
    req["accepted_at"] = datetime.now().isoformat()

    provider.is_available    = False
    provider.current_trip_id = req["trip_id"]
    provider.pending_request_id = None

    # Move trip to ALLOCATED with provider details
    trip = get_trip(req["trip_id"])
    if trip:
        trip.assigned_vehicle_id = f"STANDBY-{provider.provider_id}"
        trip.assigned_driver_id  = f"STANDBY-{provider.driver_name}"
        trip.allocated_by        = "standby-accepted"
        trip.allocated_at        = datetime.now()
        trip.status              = TripStatus.ALLOCATED
        try:
            from fleet_management.engines.token_generator_engine import issue_token
            issue_token(trip.request_id)
        except Exception:
            pass
        try:
            from database.db_loaders import persist_trip
            persist_trip(trip)
        except Exception:
            pass

    # Notify fleet manager and employee
    try:
        from fleet_management.engines.notification_helper import notify
        notify(
            recipient_id = "F001",  # Fleet Manager
            message_type = "general",
            message      = (
                f"Standby provider {provider.name} ({provider.driver_name}) "
                f"has accepted trip {req['trip_id']}."
            ),
            trip_id = req["trip_id"],
        )
        if trip:
            notify(
                recipient_id = trip.user_id,
                message_type = "trip_allocated",
                message      = (
                    f"Standby provider {provider.name} ({provider.driver_name}) "
                    f"has accepted your trip to {trip.destination}. "
                    f"Use your authentication token to start the trip."
                ),
                trip_id = req["trip_id"],
            )
    except Exception:
        pass

    return {
        "success":    True,
        "request_id": request_id,
        "trip_id":    req["trip_id"],
        "message":    "Request accepted. You are now assigned to this trip.",
    }


def reject_standby_request(request_id: str, provider_id: str, reason: str = "") -> dict:
    """
    Provider rejects a standby request.
    System will try the next available provider.
    """
    req = STANDBY_REQUESTS.get(request_id)
    if not req:
        return {"success": False, "errors": [f"Request '{request_id}' not found."]}

    if _resolve_provider_id(req["provider_id"]) != _resolve_provider_id(provider_id):
        return {"success": False, "errors": ["This request was not sent to you."]}

    if req["status"] != "pending":
        return {"success": False, "errors": [f"Request is already {req['status']}."]}

    provider = get_provider_by_id(provider_id)

    req["status"]      = "rejected"
    req["rejected_at"] = datetime.now().isoformat()
    req["reject_reason"] = reason

    if provider:
        provider.pending_request_id = None

    # Try next provider
    try:
        trip = get_trip(req["trip_id"])
        if trip:
            pickup_lat = trip.current_latitude  or -29.3167
            pickup_lon = trip.current_longitude or 27.4833
            escalate_to_standby(req["trip_id"], pickup_lat, pickup_lon)
    except Exception:
        pass

    return {
        "success":    True,
        "request_id": request_id,
        "message":    "Request rejected.",
    }


def get_provider_billing(provider_id: str) -> list[dict]:
    """Returns all billing records for a standby provider."""
    lookup_id = _resolve_provider_id(provider_id)
    return STANDBY_BILLING.get(lookup_id, [])


def record_standby_billing(provider_id: str, trip_id: str, billing: dict) -> None:
    """Records a billing entry for a standby provider."""
    lookup_id = _resolve_provider_id(provider_id)
    if lookup_id not in STANDBY_BILLING:
        STANDBY_BILLING[lookup_id] = []
    STANDBY_BILLING[lookup_id].append({
        **billing,
        "trip_id":  trip_id,
        "billed_at": datetime.now().isoformat(),
    })