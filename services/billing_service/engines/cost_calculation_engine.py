"""
billing_service/engines/cost_calculation_engine.py
----------------------------------------------------
Responsible for:
  1. Applying the standardized CPK formula for government and provider trips
  2. Ensuring calculations follow official rate tables
  3. Returning calculated outputs to the Billing Record Manager

Design reference:
  "Cost Calculation Engine:
   - Applies the standardized CPK formula:
       distance = end_km - start_km
       trip_cost = distance × vehicle_rate_per_km
       provider_payout = distance × provider_rate_per_km (if applicable)
   - Ensures calculations follow official rate tables
   - Sends calculated outputs to the Billing Record Manager"

CPK Rates (LSL per km) — see billing_service/models.py for full derivation.
"""

import logging
from typing import Optional

from billing_service.models import (
    BillingCategory,
    GOVERNMENT_RATES_LSL_PER_KM,
    PROVIDER_RATES_LSL_PER_KM,
)

logger = logging.getLogger(__name__)


# ===========================================================================
# MAIN FUNCTION
# ===========================================================================

# Waiting time rate for private providers — M25/hr after 30min free window
# Based on research: Lesotho Labour Code overtime at 1.33x normal rate
# Government driver avg M6,000/month ÷ 195 working hours = M30.77/hr
# Private provider rate: M25/hr (slightly lower as market rate)
WAITING_TIME_RATE_LSL_PER_HOUR = 25.0
WAITING_TIME_FREE_WINDOW_MINUTES = 30


def calculate_waiting_time_charge(
    started_at,
    departed_at,
    is_private_provider: bool = False,
) -> dict:
    """
    Calculates waiting time charge for private providers.
    Government drivers are salaried — no waiting time charge applies.

    Rules:
      - First 30 minutes: free
      - After 30 minutes: M25/hr (private providers only)
      - If driver departed within 30 mins: no charge

    Design reference:
      "Waiting time charge for standby providers —
       M25/hr after 30min wait, added to provider payout only"
    """
    if not is_private_provider:
        return {"waiting_time_lsl": 0.0, "waiting_minutes": 0, "charged": False}

    if not started_at or not departed_at:
        return {"waiting_time_lsl": 0.0, "waiting_minutes": 0, "charged": False}

    try:
        from datetime import datetime, timezone
        if isinstance(started_at, str):
            started_at  = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        if isinstance(departed_at, str):
            departed_at = datetime.fromisoformat(departed_at.replace("Z", "+00:00"))

        waiting_minutes = (departed_at - started_at).total_seconds() / 60
        if waiting_minutes <= WAITING_TIME_FREE_WINDOW_MINUTES:
            return {"waiting_time_lsl": 0.0, "waiting_minutes": round(waiting_minutes), "charged": False}

        # Charge for time beyond the free window
        chargeable_minutes = waiting_minutes - WAITING_TIME_FREE_WINDOW_MINUTES
        chargeable_hours   = chargeable_minutes / 60
        charge             = round(chargeable_hours * WAITING_TIME_RATE_LSL_PER_HOUR, 2)

        logger.info(
            f"[CostEngine] Waiting time charge: "
            f"{chargeable_minutes:.1f} min × M{WAITING_TIME_RATE_LSL_PER_HOUR}/hr = M{charge}"
        )
        return {
            "waiting_time_lsl": charge,
            "waiting_minutes":  round(waiting_minutes),
            "charged":          True,
        }
    except Exception as e:
        logger.warning(f"[CostEngine] Waiting time calc error: {e}")
        return {"waiting_time_lsl": 0.0, "waiting_minutes": 0, "charged": False}


# Deluxe billing premium — applied when Category A employee uses deluxe vehicle
DELUXE_MULTIPLIER = 1.5

def calculate_trip_cost(
    vehicle_type:        str,
    distance_km:         float,
    is_private_provider: bool  = False,
    waiting_time_lsl:    float = 0.0,
    deluxe_multiplier:   float = 1.0,
) -> dict:
    """
    Applies the CPK formula to compute trip cost and provider payout.

    Design reference:
      "trip_cost = distance × vehicle_rate_per_km"
      "provider_payout = distance × provider_rate_per_km (if applicable)"

    Args:
        vehicle_type:        Normalised vehicle type string (e.g. "sedan", "4x4")
        distance_km:         Trip distance in kilometres
        is_private_provider: True if the vehicle is a private Basotho provider

    Returns a dict with:
        - category (BillingCategory)
        - rate_per_km (float) — government rate used for ministry billing
        - trip_cost_lsl (float) — total charge to the ministry
        - provider_payout_lsl (float | None) — payout to private provider if applicable
        - errors (list[str])
    """
    vt = vehicle_type.lower().strip()

    if vt not in GOVERNMENT_RATES_LSL_PER_KM:
        error = f"No CPK rate found for vehicle type '{vt}'."
        logger.error(f"[CostEngine] {error}")
        return {
            "category":            None,
            "rate_per_km":         0.0,
            "trip_cost_lsl":       0.0,
            "provider_payout_lsl": None,
            "errors":              [error],
        }

    govt_rate = GOVERNMENT_RATES_LSL_PER_KM[vt]

    # Ministry is always billed at government rate regardless of vehicle ownership
    # Category A employees on deluxe vehicles incur a 1.5× premium
    # Design reference: "trip_cost = distance × vehicle_rate_per_km × deluxe_multiplier"
    trip_cost_lsl = round(distance_km * govt_rate * deluxe_multiplier, 2)

    # Provider payout — only applies to private Basotho provider vehicles
    # Includes: CPK payout + waiting time charges
    provider_payout_lsl: Optional[float] = None
    if is_private_provider:
        provider_rate       = PROVIDER_RATES_LSL_PER_KM[vt]
        cpk_payout          = round(distance_km * provider_rate, 2)
        provider_payout_lsl = round(cpk_payout + waiting_time_lsl, 2)
        category            = BillingCategory.PRIVATE_PROVIDER
        logger.info(
            f"[CostEngine] Private provider trip — "
            f"{distance_km} km × M{govt_rate}/km = M{trip_cost_lsl} (ministry) | "
            f"CPK: M{cpk_payout} + Waiting: M{waiting_time_lsl} = M{provider_payout_lsl} (provider payout)"
        )
    else:
        category = BillingCategory.GOVERNMENT
        logger.info(
            f"[CostEngine] Government vehicle trip — "
            f"{distance_km} km × M{govt_rate}/km = M{trip_cost_lsl}"
        )

    return {
        "category":            category,
        "rate_per_km":         round(govt_rate * deluxe_multiplier, 4),  # Effective rate
        "base_rate_per_km":    govt_rate,                                  # Standard rate
        "deluxe_multiplier":   deluxe_multiplier,
        "trip_cost_lsl":       trip_cost_lsl,
        "provider_payout_lsl": provider_payout_lsl,
        "errors":              [],
    }


def get_rate_table() -> dict:
    """
    Returns the full CPK rate table for both government and provider vehicles.
    Used by GET /billing/rates endpoint.
    """
    return {
        "government_rates_lsl_per_km": GOVERNMENT_RATES_LSL_PER_KM,
        "provider_rates_lsl_per_km":   PROVIDER_RATES_LSL_PER_KM,
        "note": (
            "Government rates derived from Lesotho fuel costs "
            "(diesel ~M15.54/L, petrol ~M15.20/L avg) plus vehicle wear and "
            "operational overhead. Provider rates = government × 1.4."
        ),
    }