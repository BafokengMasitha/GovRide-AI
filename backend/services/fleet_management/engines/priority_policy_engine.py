"""
fleet_management/engines/priority_policy_engine.py
---------------------------------------------------
Responsible for:
  1. Fetching the employee's priority tier (A, B, or C)
  2. Fetching the ministry-specific priority multiplier
  3. Checking if elevation is requested by the admin
  4. Managing the admin's biweekly elevation quota (3 per period)
  5. Flagging trips for Director digital signature when quota exhausted
  6. Computing the final numeric priority score P_i

Design reference:
  - "Priority & Policy Engine"
  - "Computes final trip priority"
  - "Uses tier, ministry importance, and elevation tokens"
  - "Outputs a single numeric priority value"

Flowchart (from design):
  Trip Request Received
    -> Fetch Employee Priority Tier (A, B, or C)
    -> Fetch Ministry-Specific Priority Multiplier
    -> Is Elevation Requested?
        Yes -> Check Admin Biweekly Quota
                  Quota Available  -> Apply Priority Delta + Deduct Token
                  Quota Exhausted  -> Flag for Director Digital Signature
        No  -> Calculate Standard Priority Weight
    -> Final Numeric Priority Score P_i

Priority Tier Base Scores:
  A (Senior officials — Directors, Ministers): 1.0
  B (Mid-level staff — managers, officers):   0.7
  C (Junior staff — clerks, assistants):      0.4

Ministry Priority Multipliers (fixed, based on operational criticality):
  Reference: Bryson (Strategic Planning for Public and Nonprofit
  Organizations, 2011) and OECD Government Fleet Management
  Guidelines (2019). Fixed multipliers ensure transparency and
  auditability in government resource allocation.

  Critical (1.5): Health, Police/Security, Emergency Services
  High     (1.3): Education, Agriculture, Water
  Standard (1.0): Finance, Public Works, Trade
  Admin    (0.8): Internal Affairs, Tourism, Forestry

Elevation Token Quota:
  3 elevations per admin per 14-day biweekly period.
  Reference: Hood (The Art of the State, 1998) — scarcity creates
  accountability. 3 tokens balances legitimate emergency use against
  preventing abuse that would make the priority system meaningless.

Elevation Formula:
  P_i = (base_tier_score * ministry_multiplier) + elevation_delta
  elevation_delta = 0.3 (fixed boost applied when elevation is granted)

Standard Formula (no elevation):
  P_i = base_tier_score * ministry_multiplier

Score range: 0.0 (lowest priority) to 1.8 (highest — Tier A, Critical ministry, elevated)
"""

from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import uuid4

from fleet_management.models import TripRequest, TripStatus
from fleet_management.engines.trip_request_processor import (
    TRIP_REQUESTS,
    EMPLOYEES,
    get_trip,
)


# ===========================================================================
# CONSTANTS
# ===========================================================================

ELEVATION_DELTA         = 0.3   # Priority boost applied when elevation granted
ELEVATION_QUOTA         = 3     # Max elevations per admin per biweekly period
ELEVATION_RESET_DAYS    = 14    # Biweekly reset cycle


# ===========================================================================
# ENUMS
# ===========================================================================

class PriorityTier(str, Enum):
    A = "A"   # Senior officials — Directors, Ministers
    B = "B"   # Mid-level staff — managers, officers
    C = "C"   # Junior staff — clerks, assistants


class MinistryTier(str, Enum):
    CRITICAL       = "critical"        # Health, Police, Emergency
    HIGH           = "high"            # Education, Agriculture, Water
    STANDARD       = "standard"        # Finance, Public Works, Trade
    ADMINISTRATIVE = "administrative"  # Internal Affairs, Tourism, Forestry


# ===========================================================================
# LOOKUP TABLES
# ===========================================================================

# Base priority score per employee tier
TIER_BASE_SCORES: dict[PriorityTier, float] = {
    PriorityTier.A: 1.0,
    PriorityTier.B: 0.7,
    PriorityTier.C: 0.4,
}

# Ministry priority multipliers — fixed, based on operational criticality
MINISTRY_MULTIPLIERS: dict[MinistryTier, float] = {
    MinistryTier.CRITICAL:       1.5,
    MinistryTier.HIGH:           1.3,
    MinistryTier.STANDARD:       1.0,
    MinistryTier.ADMINISTRATIVE: 0.8,
}

# Ministry ID -> MinistryTier mapping (mock data — replace with DB in production)
MINISTRY_TIER_MAP: dict[str, MinistryTier] = {
    "M001": MinistryTier.CRITICAL,        # Ministry of Health
    "M002": MinistryTier.HIGH,            # Ministry of Education
    "M003": MinistryTier.STANDARD,        # Ministry of Finance
    "M004": MinistryTier.ADMINISTRATIVE,  # Ministry of Tourism
}

# Employee ID -> PriorityTier mapping (mock data — replace with DB in production)
EMPLOYEE_TIER_MAP: dict[str, PriorityTier] = {
    "U001": PriorityTier.B,   # Thabo Mohapi — mid-level officer
    "U002": PriorityTier.C,   # Molupi Lekhanya — junior staff
    "U003": PriorityTier.A,   # Palesa Ramollo — senior official
}

# Admin ID -> Director ID mapping (who signs when quota exhausted)
ADMIN_DIRECTOR_MAP: dict[str, str] = {
    "A001": "DIR001",   # Mampho Nthunya's director
    "A002": "DIR002",   # Lerato Moeti's director
}


# ===========================================================================
# ELEVATION TOKEN TRACKING
# In production, store on the Admin Manager's user record in the DB.
# ===========================================================================

class ElevationRecord:
    """Tracks an admin's elevation token usage for the current biweekly period."""
    def __init__(self, admin_id: str):
        self.admin_id        = admin_id
        self.tokens_used     = 0
        self.period_start    = datetime.now()

# admin_id -> ElevationRecord
_elevation_records: dict[str, ElevationRecord] = {}


def _get_elevation_record(admin_id: str) -> ElevationRecord:
    """Gets or creates an elevation record for an admin."""
    if admin_id not in _elevation_records:
        _elevation_records[admin_id] = ElevationRecord(admin_id)
    record = _elevation_records[admin_id]

    # Auto-reset if biweekly period has elapsed
    days_since_reset = (datetime.now() - record.period_start).days
    if days_since_reset >= ELEVATION_RESET_DAYS:
        record.tokens_used  = 0
        record.period_start = datetime.now()

    return record


# ===========================================================================
# LOOKUP HELPERS
# ===========================================================================

def _get_employee_tier(user_id: str) -> PriorityTier:
    """
    Fetches the priority tier for an employee.
    Defaults to Tier C if not found — lowest priority, safest fallback.

    Design reference:
      "Fetch Employee Priority Tier: A, B, or C" (flowchart step 1)
    """
    return EMPLOYEE_TIER_MAP.get(user_id, PriorityTier.C)


def _get_ministry_multiplier(user_id: str) -> tuple[float, MinistryTier]:
    """
    Fetches the ministry-specific priority multiplier for an employee.
    Defaults to STANDARD (1.0) if ministry not found.

    Design reference:
      "Fetch Ministry-Specific Priority Multiplier" (flowchart step 2)
    """
    employee = next((u for u in EMPLOYEES if u.user_id == user_id), None)
    if not employee or not employee.ministry_id:
        return MINISTRY_MULTIPLIERS[MinistryTier.STANDARD], MinistryTier.STANDARD

    ministry_tier = MINISTRY_TIER_MAP.get(
        employee.ministry_id, MinistryTier.STANDARD
    )
    return MINISTRY_MULTIPLIERS[ministry_tier], ministry_tier


# ===========================================================================
# CORE FUNCTION
# ===========================================================================

def compute_priority_score(
    trip_id: str,
    admin_id: str,
    elevation_requested: bool = False,
) -> dict:
    """
    Computes the final numeric priority score P_i for a trip.

    Design reference:
      "Computes final trip priority"
      "Uses tier, ministry importance, and elevation tokens"
      "Outputs a single numeric priority value"

    Flowchart:
      1. Fetch employee tier
      2. Fetch ministry multiplier
      3. Is elevation requested?
          Yes -> Check admin biweekly quota
                    Available -> Apply delta + deduct token
                    Exhausted -> Flag for Director signature
          No  -> Standard priority weight
      4. Return P_i

    The score is stored on the TripRequest and used by the
    Optimization Engine to rank trips in the pending pool.

    Returns a dict with:
      - success (bool)
      - priority_score (float) — the final P_i
      - tier (PriorityTier)
      - ministry_tier (MinistryTier)
      - elevation_applied (bool)
      - requires_director_signature (bool)
      - tokens_remaining (int)
      - errors (list[str])
    """
    trip = get_trip(trip_id)
    if not trip:
        return {
            "success": False,
            "priority_score": 0.0,
            "errors": [f"Trip '{trip_id}' not found."]
        }

    # Step 1 — Fetch employee tier
    tier       = _get_employee_tier(trip.user_id)
    base_score = TIER_BASE_SCORES[tier]

    # Step 2 — Fetch ministry multiplier
    multiplier, ministry_tier = _get_ministry_multiplier(trip.user_id)

    # Step 3 — Is elevation requested?
    elevation_applied           = False
    requires_director_signature = False
    tokens_remaining            = ELEVATION_QUOTA

    if elevation_requested:
        record          = _get_elevation_record(admin_id)
        tokens_remaining = ELEVATION_QUOTA - record.tokens_used

        if record.tokens_used < ELEVATION_QUOTA:
            # Quota available — apply elevation delta and deduct token
            # Design reference: "Apply Priority Delta + Deduct Token"
            elevation_applied  = True
            record.tokens_used += 1
            tokens_remaining   = ELEVATION_QUOTA - record.tokens_used
        else:
            # Quota exhausted — flag for Director digital signature
            # Design reference: "Flag for Superior Digital Signature"
            requires_director_signature = True
            tokens_remaining            = 0

    # Step 4 — Compute final score P_i
    if elevation_applied:
        priority_score = (base_score * multiplier) + ELEVATION_DELTA
    else:
        # Standard priority weight (no elevation or elevation blocked)
        # Design reference: "Calculate Standard Priority Weight"
        priority_score = base_score * multiplier

    # Clamp to valid range
    priority_score = round(max(0.0, min(2.0, priority_score)), 4)

    # Store score on the trip for use by the Optimization Engine
    trip.priority_score = priority_score

    return {
        "success": True,
        "trip_id": trip_id,
        "priority_score": priority_score,
        "tier": tier,
        "base_score": base_score,
        "ministry_tier": ministry_tier,
        "multiplier": multiplier,
        "elevation_requested": elevation_requested,
        "elevation_applied": elevation_applied,
        "requires_director_signature": requires_director_signature,
        "director_id": ADMIN_DIRECTOR_MAP.get(admin_id) if requires_director_signature else None,
        "tokens_remaining": tokens_remaining,
        "errors": [],
    }


def approve_director_elevation(
    trip_id: str,
    director_id: str,
    admin_id: str,
) -> dict:
    """
    Director digitally approves an elevation that the admin could not
    grant due to exhausted quota.

    Design reference:
      "Flag for Superior Digital Signature" (flowchart — quota exhausted path)
      The Director overrides the quota for a single trip.
      This does NOT reset or increase the admin's quota — it is a
      one-time exception for this specific trip.

    Validation:
      1. Trip must exist
      2. Director must be the correct superior for this admin
    """
    trip = get_trip(trip_id)
    if not trip:
        return {
            "success": False,
            "errors": [f"Trip '{trip_id}' not found."]
        }

    expected_director = ADMIN_DIRECTOR_MAP.get(admin_id)
    if not expected_director or expected_director != director_id:
        return {
            "success": False,
            "errors": [
                f"Director '{director_id}' is not authorised to approve "
                f"elevations for Admin Manager '{admin_id}'."
            ]
        }

    # Compute the elevated score directly — bypasses quota check
    tier       = _get_employee_tier(trip.user_id)
    base_score = TIER_BASE_SCORES[tier]
    multiplier, ministry_tier = _get_ministry_multiplier(trip.user_id)

    priority_score = round(
        min(2.0, (base_score * multiplier) + ELEVATION_DELTA), 4
    )
    trip.priority_score = priority_score

    return {
        "success": True,
        "trip_id": trip_id,
        "priority_score": priority_score,
        "approved_by_director": director_id,
        "message": (
            f"Director elevation approved. "
            f"Priority score set to {priority_score}."
        ),
    }


def get_admin_elevation_status(admin_id: str) -> dict:
    """
    Returns an admin's current elevation token status.
    Used by the Fleet Manager dashboard and admin UI.
    """
    record           = _get_elevation_record(admin_id)
    tokens_remaining = ELEVATION_QUOTA - record.tokens_used
    days_until_reset = max(
        0,
        ELEVATION_RESET_DAYS - (datetime.now() - record.period_start).days
    )

    return {
        "admin_id": admin_id,
        "tokens_used": record.tokens_used,
        "tokens_remaining": tokens_remaining,
        "quota": ELEVATION_QUOTA,
        "period_start": record.period_start,
        "days_until_reset": days_until_reset,
    }