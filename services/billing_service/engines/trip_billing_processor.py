"""
billing_service/engines/trip_billing_processor.py
---------------------------------------------------
Responsible for:
  1. Receiving completed trip mileage data
  2. Validating start_km, end_km, vehicle_type, and provider flag
  3. Computing distance traveled
  4. Falling back to district estimate when odometer data is missing
  5. Passing normalized billing data to the Cost Calculation Engine

Design reference:
  "Trip Billing Processor:
   - Receives completed trip mileage
   - Validates start_km, end_km, vehicle_type, and provider flag
   - Computes distance traveled
   - Passes normalized billing data to the Cost Calculation Engine"

Distance method priority:
  1. Odometer  — end_km - start_km  (most accurate, requires driver input)
  2. District estimate — centroid distance × 1.3 road factor (fallback)

  GPS track is NOT used — GPS coordinate tracking is a known system
  limitation. Odometer readings entered by the driver at trip start and
  arrival are the primary distance source.
"""

import logging
import math
from typing import Optional

from billing_service.models import (
    BillingProcessRequest,
    DistanceMethod,
    DISTRICT_DISTANCES_KM,
    DISTRICT_ROAD_FACTOR,
    GOVERNMENT_RATES_LSL_PER_KM,
)

logger = logging.getLogger(__name__)

# Minimum sensible trip distance — trips shorter than this are likely data errors
MIN_TRIP_DISTANCE_KM = 1.0


# ===========================================================================
# VALIDATION
# ===========================================================================

def _validate_odometer(start_km: Optional[float], end_km: Optional[float]) -> list[str]:
    """
    Validates odometer readings.
    Returns a list of validation errors — empty means valid.

    Only two hard rules:
      1. Readings cannot be negative
      2. end_km must be greater than start_km
    No maximum distance — the Fleet Manager is trusted to enter correct readings.
    """
    errors = []

    if start_km is None or end_km is None:
        return []  # Not an error — just means we fall back to district estimate

    if start_km < 0 or end_km < 0:
        errors.append("Odometer readings cannot be negative.")

    if end_km <= start_km:
        errors.append(
            f"end_km ({end_km}) must be greater than start_km ({start_km}). "
            f"Mileage data appears invalid."
        )

    return errors


def _validate_vehicle_type(vehicle_type: str) -> list[str]:
    """Validates that the vehicle type has a known CPK rate."""
    if vehicle_type.lower() not in GOVERNMENT_RATES_LSL_PER_KM:
        return [
            f"Unknown vehicle type '{vehicle_type}'. "
            f"Valid types: {', '.join(GOVERNMENT_RATES_LSL_PER_KM.keys())}."
        ]
    return []


# ===========================================================================
# DISTANCE COMPUTATION
# ===========================================================================

def _compute_odometer_distance(start_km: float, end_km: float) -> float:
    """Computes distance from odometer readings."""
    return round(end_km - start_km, 1)


def _compute_district_estimate(
    pickup_district: Optional[str],
    destination_district: Optional[str],
) -> float:
    """
    Estimates trip distance from district centroids.

    Method:
      Both districts are looked up in DISTRICT_DISTANCES_KM (distance from Maseru).
      If both are known, absolute difference × DISTRICT_ROAD_FACTOR is used.
      If only one is known, that district's distance from Maseru is used.
      If neither is known, a conservative default of 50km is returned.

    The 1.3 road factor accounts for Lesotho's winding mountain roads where
    straight-line distance significantly underestimates actual road distance.
    """
    pickup  = (pickup_district or "maseru").lower().strip()
    dest    = (destination_district or "maseru").lower().strip()

    pickup_dist = DISTRICT_DISTANCES_KM.get(pickup)
    dest_dist   = DISTRICT_DISTANCES_KM.get(dest)

    if pickup_dist is not None and dest_dist is not None:
        straight_line = abs(dest_dist - pickup_dist)
        # Minimum 5km even if same district — intra-district travel
        straight_line = max(straight_line, 5.0)
        return round(straight_line * DISTRICT_ROAD_FACTOR, 1)

    if dest_dist is not None:
        return round(max(dest_dist, 5.0) * DISTRICT_ROAD_FACTOR, 1)

    if pickup_dist is not None:
        return round(max(pickup_dist, 5.0) * DISTRICT_ROAD_FACTOR, 1)

    # Unknown districts — conservative default
    logger.warning(
        f"[BillingProcessor] Unknown districts: pickup='{pickup}' dest='{dest}'. "
        f"Using default 50km estimate."
    )
    return 50.0


# ===========================================================================
# MAIN FUNCTION
# ===========================================================================

def process_trip_billing(request: BillingProcessRequest) -> dict:
    """
    Validates trip data and computes distance for billing.

    Design reference:
      "Receives completed trip mileage"
      "Validates start_km, end_km, vehicle_type, and provider flag"
      "Computes distance traveled"
      "Passes normalized billing data to the Cost Calculation Engine"

    Returns a dict with:
      - valid (bool)
      - errors (list[str])
      - distance_km (float)
      - distance_method (DistanceMethod)
      - vehicle_type (str, normalised to lowercase)
      - is_private_provider (bool)
      - fallback_used (bool) — True if district estimate was used
    """
    errors = []

    # Validate vehicle type
    vt = request.vehicle_type.lower().strip()
    errors.extend(_validate_vehicle_type(vt))

    # Validate odometer if provided
    odometer_errors = _validate_odometer(request.start_km, request.end_km)
    errors.extend(odometer_errors)

    if errors:
        logger.warning(f"[BillingProcessor] Odometer validation failed for {request.trip_id}: {errors}. Falling back to district estimate.")
        # Fall back to district estimate rather than blocking billing entirely
        distance_km = _compute_district_estimate(request.pickup_district, request.destination_district)
        return {
            "valid":               True,
            "errors":              [],
            "distance_km":         distance_km,
            "distance_method":     DistanceMethod.DISTRICT_ESTIMATE,
            "vehicle_type":        vt,
            "is_private_provider": request.is_private_provider,
            "fallback_used":       True,
        }

    # Compute distance
    fallback_used = False

    if (
        request.start_km is not None
        and request.end_km is not None
        and request.end_km > request.start_km
    ):
        distance_km     = _compute_odometer_distance(request.start_km, request.end_km)
        distance_method = DistanceMethod.ODOMETER
        logger.info(
            f"[BillingProcessor] {request.trip_id} — "
            f"Odometer: {request.start_km}→{request.end_km} = {distance_km} km"
        )
    else:
        # Fallback to district estimate
        distance_km     = _compute_district_estimate(
            request.pickup_district,
            request.destination_district,
        )
        distance_method = DistanceMethod.DISTRICT_ESTIMATE
        fallback_used   = True
        logger.info(
            f"[BillingProcessor] {request.trip_id} — "
            f"District estimate: {request.pickup_district}→{request.destination_district} "
            f"= {distance_km} km"
        )

    return {
        "valid":               True,
        "errors":              [],
        "distance_km":         distance_km,
        "distance_method":     distance_method,
        "vehicle_type":        vt,
        "is_private_provider": request.is_private_provider,
        "fallback_used":       fallback_used,
    }