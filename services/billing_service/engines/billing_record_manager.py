"""
billing_service/engines/billing_record_manager.py
---------------------------------------------------
Responsible for:
  1. Generating structured billing records
  2. Storing billing records for audits and reporting
  3. Managing ministry budgets (set, track, warn on threshold)
  4. Providing monthly/real-time summaries to administrators

Design reference:
  "Billing Record Manager:
   - Generates structured billing records
   - Tags each entry with: Ministry, Vehicle ID, Driver, Provider, Total cost
   - Stores billing records for audits and reporting
   - Provides monthly/real-time summaries to administrators"

Budget tracking:
  Lesotho fiscal year: April–March (e.g. "2025/26")
  Admin Manager enters ministry transport budget.
  System tracks cumulative spend and warns at 80% utilisation.

In-memory storage:
  Production: replace BILLING_RECORDS and MINISTRY_BUDGETS with DB tables.
"""

import logging
from datetime import datetime
from uuid import uuid4
from typing import Optional
from collections import defaultdict

from billing_service.models import (
    BillingRecord,
    BillingCategory,
    BillingProcessRequest,
    DistanceMethod,
    MinistryBudget,
    BudgetSetRequest,
)

logger = logging.getLogger(__name__)

# Add at the top after imports
BILLING_RECORDS: list[BillingRecord] = []
_BILLING_LOADED = False

def _ensure_billing_loaded():
    global _BILLING_LOADED, BILLING_RECORDS
    if _BILLING_LOADED:
        return
    try:
        from database.db_loaders import load_billing_records
        BILLING_RECORDS = load_billing_records()
        print(f"[Billing] Loaded {len(BILLING_RECORDS)} records from DB")
    except Exception as e:
        print(f"[Billing] Could not load from DB: {e}")
    _BILLING_LOADED = True

# Then update get_all_records():
def get_all_records() -> list[BillingRecord]:
    _ensure_billing_loaded()
    return sorted(BILLING_RECORDS, key=lambda r: r.billed_at, reverse=True)
# ===========================================================================
# IN-MEMORY STORES
# Production: replace with database tables
# ===========================================================================

# All billing records — ministry billing history
BILLING_RECORDS: list[BillingRecord] = []

# Ministry budgets keyed by ministry_id
MINISTRY_BUDGETS: dict[str, MinistryBudget] = {}

# Budget warning threshold — notify admin at this % utilisation
BUDGET_WARNING_THRESHOLD = 0.80


# ===========================================================================
# HELPERS
# ===========================================================================

def _current_fiscal_year() -> str:
    """
    Returns the current Lesotho fiscal year string (April–March).
    e.g. if today is November 2025, returns "2025/26"
        if today is February 2026, returns "2025/26"
        if today is April 2026, returns "2026/27"
    """
    now = datetime.now()
    if now.month >= 4:
        return f"{now.year}/{str(now.year + 1)[-2:]}"
    else:
        return f"{now.year - 1}/{str(now.year)[-2:]}"


def _billing_id() -> str:
    return f"BL-{uuid4().hex[:8].upper()}"


# ===========================================================================
# BILLING RECORD OPERATIONS
# ===========================================================================

def create_billing_record(
    request:             BillingProcessRequest,
    distance_km:         float,
    distance_method:     DistanceMethod,
    rate_per_km:         float,
    trip_cost_lsl:       float,
    category:            BillingCategory,
    provider_payout_lsl: Optional[float] = None,
    is_deluxe:           bool             = False,
    deluxe_multiplier:   float            = 1.0,
) -> BillingRecord:
    """
    Creates and stores a structured billing record.

    Design reference:
      "Generate structured billing records"
      "Tags each entry with: Ministry, Vehicle ID, Driver, Provider, Total cost"
    """
    district_route = None
    if request.pickup_district and request.destination_district:
        district_route = f"{request.pickup_district} → {request.destination_district}"
    elif request.destination_district:
        district_route = f"→ {request.destination_district}"

    record = BillingRecord(
        billing_id          = _billing_id(),
        trip_id             = request.trip_id,
        ministry_id         = request.ministry_id,
        employee_id         = "",           # Populated from trip data by API layer
        vehicle_id          = request.vehicle_id,
        vehicle_type        = request.vehicle_type.lower(),
        driver_id           = request.driver_id,
        is_private_provider = request.is_private_provider,
        pickup_district     = request.pickup_district,
        destination_district= request.destination_district,
        district_route      = district_route,
        start_km            = request.start_km,
        end_km              = request.end_km,
        distance_km         = distance_km,
        distance_method     = distance_method,
        rate_per_km         = rate_per_km,
        trip_cost_lsl       = trip_cost_lsl,
        provider_payout_lsl = provider_payout_lsl,
        category            = category,
        is_deluxe           = is_deluxe,
        deluxe_multiplier   = deluxe_multiplier,
        fiscal_year         = _current_fiscal_year(),
    )

    BILLING_RECORDS.append(record)

    logger.info(
        f"[BillingRecordManager] Created {record.billing_id} — "
        f"Trip: {request.trip_id} | Ministry: {request.ministry_id} | "
        f"M{trip_cost_lsl:.2f} | {distance_method.value}"
    )
    try:
        from database.db_loaders import persist_billing_record
        persist_billing_record(record)
    except Exception as e:
        print(f"[Billing] Failed to persist: {e}")
    

    return record


def get_record_by_id(billing_id: str) -> Optional[BillingRecord]:
    """Fetches a single billing record by ID."""
    return next((r for r in BILLING_RECORDS if r.billing_id == billing_id), None)


def get_records_by_trip(trip_id: str) -> list[BillingRecord]:
    """Returns all billing records for a trip."""
    return [r for r in BILLING_RECORDS if r.trip_id == trip_id]


def get_records_by_ministry(ministry_id: str) -> list[BillingRecord]:
    """Returns all billing records for a ministry."""
    return [r for r in BILLING_RECORDS if r.ministry_id == ministry_id]


def get_all_records() -> list[BillingRecord]:
    """Returns all billing records, most recent first."""
    return sorted(BILLING_RECORDS, key=lambda r: r.billed_at, reverse=True)


# ===========================================================================
# SUMMARY
# ===========================================================================

def get_billing_summary() -> dict:
    """
    Returns a billing summary across all ministries.

    Design reference:
      "Provides monthly/real-time summaries to administrators"
      "Ministry trip charge, provider payout, billing record, summaries
       -> Outputs to Admin and Fleet Management"
    """
    records = BILLING_RECORDS

    total_cost       = sum(r.trip_cost_lsl for r in records)
    govt_cost        = sum(r.trip_cost_lsl for r in records if r.category == BillingCategory.GOVERNMENT)
    provider_cost    = sum(r.trip_cost_lsl for r in records if r.category == BillingCategory.PRIVATE_PROVIDER)
    provider_payout  = sum(r.provider_payout_lsl or 0 for r in records)
    total_distance   = sum(r.distance_km for r in records)

    # Monthly breakdown
    monthly: dict[str, dict] = defaultdict(lambda: {"trips": 0, "total_lsl": 0.0})
    for r in records:
        key = r.billed_at.strftime("%b %Y")
        monthly[key]["trips"]     += 1
        monthly[key]["total_lsl"] += r.trip_cost_lsl

    return {
        "total_records":        len(records),
        "total_cost_lsl":       round(total_cost, 2),
        "government_cost_lsl":  round(govt_cost, 2),
        "provider_cost_lsl":    round(provider_cost, 2),
        "provider_payout_lsl":  round(provider_payout, 2),
        "total_distance_km":    round(total_distance, 1),
        "records":              [r.model_dump() for r in get_all_records()],
        "monthly": [
            {"month_year": k, "trips": v["trips"], "total_lsl": round(v["total_lsl"], 2)}
            for k, v in sorted(monthly.items(), key=lambda x: x[0])
        ],
    }


def get_ministry_summary(ministry_id: str) -> dict:
    """
    Returns billing summary for a specific ministry with budget tracking.
    """
    records = get_records_by_ministry(ministry_id)
    fiscal_year = _current_fiscal_year()

    total_spent = sum(r.trip_cost_lsl for r in records)

    budget = MINISTRY_BUDGETS.get(ministry_id)
    budget_lsl   = budget.total_budget_lsl if budget else 0.0
    remaining    = max(0.0, budget_lsl - total_spent) if budget else 0.0
    utilisation  = round(total_spent / budget_lsl, 4) if budget_lsl > 0 else 0.0

    # Monthly breakdown
    monthly: dict[str, dict] = defaultdict(lambda: {"trips": 0, "total_lsl": 0.0})
    for r in records:
        key = r.billed_at.strftime("%b %Y")
        monthly[key]["trips"]     += 1
        monthly[key]["total_lsl"] += r.trip_cost_lsl

    return {
        "ministry_id":      ministry_id,
        "fiscal_year":      fiscal_year,
        "trip_count":       len(records),
        "spent_lsl":        round(total_spent, 2),
        "budget_lsl":       budget_lsl,
        "remaining_lsl":    round(remaining, 2),
        "utilisation_pct":  round(utilisation * 100, 1),
        "period":           budget.fiscal_year if budget else fiscal_year,
        "budget_warning":   utilisation >= BUDGET_WARNING_THRESHOLD if budget else False,
        "monthly": [
            {"month_year": k, "trips": v["trips"], "total_lsl": round(v["total_lsl"], 2)}
            for k, v in sorted(monthly.items(), key=lambda x: x[0])
        ],
    }


# ===========================================================================
# BUDGET OPERATIONS
# ===========================================================================

def set_ministry_budget(ministry_id: str, request: BudgetSetRequest) -> MinistryBudget:
    """
    Sets or updates a ministry's transport budget for the fiscal year.
    """
    budget = MinistryBudget(
        ministry_id      = ministry_id,
        fiscal_year      = request.fiscal_year,
        total_budget_lsl = request.total_budget_lsl,
        notes            = request.notes,
        set_by           = request.set_by,
    )
    MINISTRY_BUDGETS[ministry_id] = budget

    logger.info(
        f"[BillingRecordManager] Budget set — Ministry: {ministry_id} | "
        f"FY: {request.fiscal_year} | M{request.total_budget_lsl:,.2f}"
    )
    return budget


def get_ministry_budget(ministry_id: str) -> Optional[MinistryBudget]:
    """Returns the current budget for a ministry, or None if not set."""
    return MINISTRY_BUDGETS.get(ministry_id)


def check_budget_warning(ministry_id: str) -> dict:
    """
    Checks if a ministry is approaching or over budget.
    Returns warning info used by the notification system.
    """
    summary = get_ministry_summary(ministry_id)
    utilisation = summary["utilisation_pct"] / 100

    if not summary["budget_lsl"]:
        return {"warning": False, "over_budget": False, "utilisation": 0.0}

    return {
        "warning":      utilisation >= BUDGET_WARNING_THRESHOLD,
        "over_budget":  utilisation >= 1.0,
        "utilisation":  utilisation,
        "spent_lsl":    summary["spent_lsl"],
        "budget_lsl":   summary["budget_lsl"],
        "remaining_lsl": summary["remaining_lsl"],
    }