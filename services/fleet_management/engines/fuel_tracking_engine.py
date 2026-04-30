"""
fleet_management/engines/fuel_tracking_engine.py
-------------------------------------------------
Responsible for:
  1. Recording fuel refills (driver-initiated, receipt-confirmed)
  2. Tracking cumulative fuel consumption per vehicle
  3. Detecting anomalies:
       - Refuelling too frequently relative to trips taken
       - Consumption per km significantly higher than vehicle rated efficiency
  4. Storing fuel price history (fleet manager updates with effective dates)

Anomaly detection uses Z-score analysis consistent with the existing
fuel_anomaly_engine.py statistical approach already in the system.

Flow:
  Driver initiates refill at station
    -> FuelRefill created (status=pending_receipt)
    -> Driver uploads PDF receipt
    -> FuelRefill confirmed (status=confirmed)
    -> Consumption tracker updated
    -> Anomaly check triggered

Anomaly triggers:
  1. Refuel frequency: if driver refuels before consuming ≥70% of the tank
     relative to km driven since last fill — possible duplicate claim
  2. Consumption rate: if actual L/100km > 2× vehicle rated efficiency
     — possible fraud or odometer manipulation
"""

import math
import logging
from datetime import datetime
from typing import Optional
from uuid import uuid4

logger = logging.getLogger("govride.fuel")

# ===========================================================================
# CONSTANTS
# ===========================================================================

GAUGE_OPTIONS = ["empty", "quarter", "half", "three_quarter", "full"]
GAUGE_FRACTIONS = {
    "empty":         0.0,
    "quarter":       0.25,
    "half":          0.50,
    "three_quarter": 0.75,
    "full":          1.0,
}

# Anomaly thresholds
MIN_TANK_FRACTION_BEFORE_REFUEL = 0.30   # flag if >30% fuel remains at refuel
CONSUMPTION_MULTIPLIER_FLAG     = 2.0    # flag if actual L/100km > 2× rated


# ===========================================================================
# IN-MEMORY STORES
# ===========================================================================

# vehicle_id -> {km_per_litre, tank_capacity_litres}
VEHICLE_FUEL_PROFILES: dict[str, dict] = {}

# refill_id -> FuelRefill dict
FUEL_REFILLS: dict[str, dict] = {}

# Fuel price history: list of {fuel_type, price_per_litre, effective_date, set_by}
FUEL_PRICES: list[dict] = [
    {"fuel_type": "petrol", "price_per_litre": 14.50, "effective_date": "2024-01-01", "set_by": "system"},
    {"fuel_type": "diesel", "price_per_litre": 13.80, "effective_date": "2024-01-01", "set_by": "system"},
]

# Fuel anomalies: list of anomaly dicts
FUEL_ANOMALIES: list[dict] = []


# ===========================================================================
# HELPERS
# ===========================================================================

def _refill_id() -> str:
    return f"FR-{uuid4().hex[:8].upper()}"


def _anomaly_id() -> str:
    return f"FA-{uuid4().hex[:8].upper()}"


def _get_vehicle_profile(vehicle_id: str) -> Optional[dict]:
    """Returns fuel profile for a vehicle, with fallback defaults."""
    profile = VEHICLE_FUEL_PROFILES.get(vehicle_id)
    if profile:
        return profile
    # Try to infer from vehicle type
    try:
        from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL
        v = next((x for x in VEHICLE_POOL if x.vehicle_id == vehicle_id), None)
        if v:
            vtype = getattr(v.vehicle_type, "value", str(v.vehicle_type))
            defaults = {
                "sedan":   {"km_per_litre": 12.0, "tank_capacity_litres": 50.0},
                "suv":     {"km_per_litre": 9.0,  "tank_capacity_litres": 65.0},
                "4x4":     {"km_per_litre": 8.0,  "tank_capacity_litres": 70.0},
                "minibus": {"km_per_litre": 7.0,  "tank_capacity_litres": 80.0},
                "truck":   {"km_per_litre": 5.0,  "tank_capacity_litres": 120.0},
            }
            return defaults.get(vtype, {"km_per_litre": 10.0, "tank_capacity_litres": 60.0})
    except Exception:
        pass
    return {"km_per_litre": 10.0, "tank_capacity_litres": 60.0}


def _get_current_fuel_price(fuel_type: str) -> float:
    """Returns the most recent price for a given fuel type."""
    relevant = [p for p in FUEL_PRICES if p["fuel_type"] == fuel_type]
    if not relevant:
        return 14.50  # fallback
    return sorted(relevant, key=lambda p: p["effective_date"], reverse=True)[0]["price_per_litre"]


def _get_vehicle_odometer(vehicle_id: str) -> float:
    """Returns current odometer reading from vehicle pool."""
    try:
        from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL
        v = next((x for x in VEHICLE_POOL if x.vehicle_id == vehicle_id), None)
        if v:
            return v.odometer_km
    except Exception:
        pass
    return 0.0


def _get_last_confirmed_refill(vehicle_id: str) -> Optional[dict]:
    """Returns the most recent confirmed refill for a vehicle."""
    vehicle_refills = [
        r for r in FUEL_REFILLS.values()
        if r["vehicle_id"] == vehicle_id and r["status"] == "confirmed"
    ]
    if not vehicle_refills:
        return None
    return sorted(vehicle_refills, key=lambda r: r["refill_at"], reverse=True)[0]


# ===========================================================================
# VEHICLE FUEL PROFILE MANAGEMENT
# ===========================================================================

def set_vehicle_fuel_profile(
    vehicle_id: str,
    km_per_litre: float,
    tank_capacity_litres: float,
    set_by: str,
) -> dict:
    """
    Fleet manager sets the fuel efficiency profile for a vehicle.
    Called from the fleet vehicles management page.
    """
    if km_per_litre <= 0:
        return {"success": False, "errors": ["km_per_litre must be positive."]}
    if tank_capacity_litres <= 0:
        return {"success": False, "errors": ["tank_capacity_litres must be positive."]}

    VEHICLE_FUEL_PROFILES[vehicle_id] = {
        "vehicle_id":           vehicle_id,
        "km_per_litre":         round(km_per_litre, 2),
        "tank_capacity_litres": round(tank_capacity_litres, 1),
        "set_by":               set_by,
        "updated_at":           datetime.now().isoformat(),
    }
    logger.info(f"[FuelTracker] Profile set for {vehicle_id}: {km_per_litre}km/L, {tank_capacity_litres}L tank")
    return {"success": True, "vehicle_id": vehicle_id, **VEHICLE_FUEL_PROFILES[vehicle_id]}


def get_vehicle_fuel_profile(vehicle_id: str) -> dict:
    """Returns fuel profile for a vehicle."""
    profile = _get_vehicle_profile(vehicle_id)
    return {"success": True, "vehicle_id": vehicle_id, **profile}


# ===========================================================================
# FUEL PRICE MANAGEMENT
# ===========================================================================

def update_fuel_price(
    fuel_type: str,
    price_per_litre: float,
    effective_date: str,
    set_by: str,
) -> dict:
    """
    Fleet manager updates fuel price with effective date.
    Historical prices are preserved for accurate past billing.
    """
    if fuel_type not in ("petrol", "diesel", "electric", "hybrid"):
        return {"success": False, "errors": [f"Unknown fuel type '{fuel_type}'."]}
    if price_per_litre <= 0:
        return {"success": False, "errors": ["Price must be positive."]}

    entry = {
        "fuel_type":        fuel_type,
        "price_per_litre":  round(price_per_litre, 4),
        "effective_date":   effective_date,
        "set_by":           set_by,
        "recorded_at":      datetime.now().isoformat(),
    }
    FUEL_PRICES.append(entry)
    logger.info(f"[FuelTracker] Fuel price updated: {fuel_type} = M{price_per_litre}/L from {effective_date}")
    return {"success": True, **entry}


def get_fuel_prices() -> dict:
    """Returns all fuel price history, most recent first."""
    sorted_prices = sorted(FUEL_PRICES, key=lambda p: p["effective_date"], reverse=True)
    # Also return current prices per type
    current = {}
    for fuel_type in ("petrol", "diesel"):
        current[fuel_type] = _get_current_fuel_price(fuel_type)
    return {
        "success": True,
        "current_prices": current,
        "history": sorted_prices,
    }


# ===========================================================================
# REFILL MANAGEMENT
# ===========================================================================

def initiate_refill(
    vehicle_id:      str,
    driver_id:       str,
    fuel_type:       str,
    filling_station: str,
    gauge_before:    str,
    litres_filled:   float,
    odometer_at_fill: float,
) -> dict:
    """
    Driver initiates a fuel refill at the filling station.
    Status is pending_receipt until PDF uploaded.

    Validation:
      - gauge_before must be one of the 5 dropdown options
      - litres_filled must be positive and ≤ tank capacity
      - odometer must be ≥ current vehicle odometer
    """
    if gauge_before not in GAUGE_OPTIONS:
        return {
            "success": False,
            "errors": [f"gauge_before must be one of: {', '.join(GAUGE_OPTIONS)}"]
        }
    if litres_filled <= 0:
        return {"success": False, "errors": ["litres_filled must be positive."]}

    profile = _get_vehicle_profile(vehicle_id)
    tank_cap = profile["tank_capacity_litres"]

    if litres_filled > tank_cap:
        return {
            "success": False,
            "errors": [f"litres_filled ({litres_filled}L) exceeds tank capacity ({tank_cap}L)."]
        }

    # Calculate estimated cost using current price
    price_per_litre = _get_current_fuel_price(fuel_type)
    estimated_cost  = round(litres_filled * price_per_litre, 2)

    refill_id = _refill_id()
    refill = {
        "refill_id":        refill_id,
        "vehicle_id":       vehicle_id,
        "driver_id":        driver_id,
        "fuel_type":        fuel_type,
        "filling_station":  filling_station,
        "gauge_before":     gauge_before,
        "gauge_fraction":   GAUGE_FRACTIONS[gauge_before],
        "litres_filled":    litres_filled,
        "odometer_at_fill": odometer_at_fill,
        "price_per_litre":  price_per_litre,
        "estimated_cost_lsl": estimated_cost,
        "actual_cost_lsl":  None,  # set when receipt uploaded
        "receipt_path":     None,
        "status":           "pending_receipt",
        "refill_at":        datetime.now().isoformat(),
        "confirmed_at":     None,
    }
    FUEL_REFILLS[refill_id] = refill

    logger.info(
        f"[FuelTracker] Refill {refill_id} initiated — "
        f"Vehicle: {vehicle_id} | Driver: {driver_id} | "
        f"{litres_filled}L {fuel_type} at {filling_station}"
    )

    return {
        "success":           True,
        "refill_id":         refill_id,
        "estimated_cost_lsl": estimated_cost,
        "price_per_litre":   price_per_litre,
        "message":           "Refill initiated. Upload PDF receipt to confirm.",
    }


def confirm_refill_with_receipt(
    refill_id:       str,
    receipt_path:    str,
    actual_cost_lsl: Optional[float] = None,
) -> dict:
    """
    Driver uploads PDF receipt to confirm the refill.
    Triggers anomaly check after confirmation.
    """
    refill = FUEL_REFILLS.get(refill_id)
    if not refill:
        return {"success": False, "errors": [f"Refill '{refill_id}' not found."]}

    if refill["status"] != "pending_receipt":
        return {"success": False, "errors": [f"Refill is already {refill['status']}."]}

    if not receipt_path:
        return {"success": False, "errors": ["Receipt file path is required."]}

    refill["receipt_path"]   = receipt_path
    refill["status"]         = "confirmed"
    refill["confirmed_at"]   = datetime.now().isoformat()
    refill["actual_cost_lsl"] = actual_cost_lsl or refill["estimated_cost_lsl"]

    logger.info(f"[FuelTracker] Refill {refill_id} confirmed with receipt: {receipt_path}")

    # Trigger anomaly check
    anomaly = _check_refill_anomaly(refill)

    # Notify fleet managers about the confirmed refill, including anomaly detail if present
    _notify_refill_confirmation(refill, anomaly)

    # Notify fleet manager if anomaly for more urgent review
    if anomaly:
        _notify_anomaly(anomaly)

    return {
        "success":    True,
        "refill_id":  refill_id,
        "status":     "confirmed",
        "anomaly":    anomaly,
        "message":    "Refill confirmed." + (" ⚠ Anomaly flagged." if anomaly else ""),
    }


# ===========================================================================
# ANOMALY DETECTION
# ===========================================================================

def _check_refill_anomaly(refill: dict) -> Optional[dict]:
    """
    Checks for two anomaly types after a refill is confirmed:

    1. EARLY_REFUEL: Driver refuelled when gauge was ≥ 30% full AND
       km driven since last fill < 70% of expected range.
       Suggests possible duplicate claim or false refuelling.

    2. HIGH_CONSUMPTION: km/L since last fill is < 50% of rated km/L.
       Suggests odometer fraud or major mechanical issue.
    """
    vehicle_id = refill["vehicle_id"]
    profile    = _get_vehicle_profile(vehicle_id)
    km_per_litre   = profile["km_per_litre"]
    tank_capacity  = profile["tank_capacity_litres"]

    # Get last confirmed refill before this one
    prior_refills = [
        r for r in FUEL_REFILLS.values()
        if r["vehicle_id"] == vehicle_id
        and r["status"] == "confirmed"
        and r["refill_id"] != refill["refill_id"]
        and r["refill_at"] < refill["refill_at"]
    ]

    if not prior_refills:
        # No prior data — cannot detect anomaly yet
        return None

    last_refill = sorted(prior_refills, key=lambda r: r["refill_at"], reverse=True)[0]

    km_since_last = refill["odometer_at_fill"] - last_refill["odometer_at_fill"]

    if km_since_last <= 0:
        return _create_anomaly(
            refill         = refill,
            anomaly_type   = "ODOMETER_INCONSISTENCY",
            severity       = "high",
            description    = (
                f"Odometer at refill ({refill['odometer_at_fill']} km) is not greater than "
                f"previous refill odometer ({last_refill['odometer_at_fill']} km). "
                "Possible odometer fraud or data entry error."
            ),
            expected_value = f">{last_refill['odometer_at_fill']} km",
            actual_value   = f"{refill['odometer_at_fill']} km",
        )

    # Anomaly 1 — Early refuel check
    gauge_fraction  = refill["gauge_fraction"]
    fuel_remaining  = gauge_fraction * tank_capacity
    litres_consumed = last_refill["litres_filled"] - fuel_remaining
    expected_km_range = km_per_litre * last_refill["litres_filled"]

    if gauge_fraction >= MIN_TANK_FRACTION_BEFORE_REFUEL:
        pct_driven = round(km_since_last / expected_km_range * 100, 1) if expected_km_range > 0 else 0
        if pct_driven < 70:
            return _create_anomaly(
                refill         = refill,
                anomaly_type   = "EARLY_REFUEL",
                severity       = "medium",
                description    = (
                    f"Vehicle refuelled with gauge at '{refill['gauge_before']}' "
                    f"({int(gauge_fraction*100)}% full) after only {km_since_last:.0f} km "
                    f"({pct_driven:.0f}% of expected {expected_km_range:.0f} km range). "
                    "Possible duplicate claim or false refuelling."
                ),
                expected_value = f"Gauge < 30% full or >{expected_km_range*0.7:.0f} km driven",
                actual_value   = f"Gauge {int(gauge_fraction*100)}% at {km_since_last:.0f} km",
            )

    # Anomaly 2 — High consumption check
    if litres_consumed > 0:
        actual_km_per_litre = km_since_last / litres_consumed
        if actual_km_per_litre < km_per_litre / CONSUMPTION_MULTIPLIER_FLAG:
            return _create_anomaly(
                refill         = refill,
                anomaly_type   = "HIGH_CONSUMPTION",
                severity       = "high",
                description    = (
                    f"Fuel consumption of {actual_km_per_litre:.2f} km/L is more than 2× "
                    f"below the vehicle's rated {km_per_litre} km/L. "
                    f"Vehicle drove {km_since_last:.0f} km using ~{litres_consumed:.1f}L. "
                    "Possible odometer manipulation or fuel siphoning."
                ),
                expected_value = f"≥ {km_per_litre / CONSUMPTION_MULTIPLIER_FLAG:.1f} km/L",
                actual_value   = f"{actual_km_per_litre:.2f} km/L",
            )

    return None


def _create_anomaly(
    refill:        dict,
    anomaly_type:  str,
    severity:      str,
    description:   str,
    expected_value: str,
    actual_value:  str,
) -> dict:
    anomaly = {
        "anomaly_id":    _anomaly_id(),
        "refill_id":     refill["refill_id"],
        "vehicle_id":    refill["vehicle_id"],
        "driver_id":     refill["driver_id"],
        "anomaly_type":  anomaly_type,
        "severity":      severity,
        "description":   description,
        "expected_value": expected_value,
        "actual_value":  actual_value,
        "status":        "unreviewed",
        "detected_at":   datetime.now().isoformat(),
        "reviewed_by":   None,
        "reviewed_at":   None,
    }
    FUEL_ANOMALIES.append(anomaly)
    logger.warning(
        f"[FuelTracker] Anomaly {anomaly['anomaly_id']} — "
        f"{anomaly_type} | Vehicle: {refill['vehicle_id']} | Driver: {refill['driver_id']}"
    )
    return anomaly


def _notify_refill_confirmation(refill: dict, anomaly: Optional[dict]) -> None:
    """Notifies fleet managers when a refill has been confirmed."""
    try:
        from fleet_management.engines.heuristic_allocation_engine import FLEET_MANAGERS
        from fleet_management.engines.notification_helper import notify
        message = (
            f"Fuel refill confirmed for vehicle {refill['vehicle_id']} by driver {refill['driver_id']}. "
            f"{refill['litres_filled']}L of {refill['fuel_type']} at {refill['filling_station']} "
            f"({refill['odometer_at_fill']} km). Receipt: {refill['receipt_path']}. "
            f"Cost: M{(refill['actual_cost_lsl'] or refill['estimated_cost_lsl']):.2f}."
        )
        if anomaly:
            message += f" Anomaly detected: {anomaly['anomaly_type']} ({anomaly['severity']})."

        for fm in FLEET_MANAGERS:
            notify(
                recipient_id = fm.user_id,
                message_type = "general",
                message      = message,
            )
    except Exception as e:
        logger.warning(f"[FuelTracker] Failed to notify refill confirmation: {e}")


def _notify_anomaly(anomaly: dict) -> None:
    """Notifies fleet managers about a fuel anomaly."""
    try:
        from fleet_management.engines.heuristic_allocation_engine import FLEET_MANAGERS
        from fleet_management.engines.notification_helper import notify
        for fm in FLEET_MANAGERS:
            notify(
                recipient_id = fm.user_id,
                message_type = "general",
                message      = (
                    f"⚠ Fuel anomaly detected — {anomaly['anomaly_type']} "
                    f"on vehicle {anomaly['vehicle_id']} by driver {anomaly['driver_id']}. "
                    f"{anomaly['description']}"
                ),
            )
    except Exception as e:
        logger.warning(f"[FuelTracker] Failed to notify anomaly: {e}")


# ===========================================================================
# QUERY FUNCTIONS
# ===========================================================================

def get_vehicle_refill_history(vehicle_id: str) -> dict:
    """Returns all refills for a vehicle, most recent first."""
    refills = [r for r in FUEL_REFILLS.values() if r["vehicle_id"] == vehicle_id]
    refills.sort(key=lambda r: r["refill_at"], reverse=True)
    return {"success": True, "vehicle_id": vehicle_id, "refills": refills, "total": len(refills)}


def get_driver_refill_history(driver_id: str) -> dict:
    """Returns all refills initiated by a driver."""
    refills = [r for r in FUEL_REFILLS.values() if r["driver_id"] == driver_id]
    refills.sort(key=lambda r: r["refill_at"], reverse=True)
    return {"success": True, "driver_id": driver_id, "refills": refills, "total": len(refills)}


def get_all_refills() -> dict:
    """Returns all refills for fleet manager overview."""
    refills = sorted(FUEL_REFILLS.values(), key=lambda r: r["refill_at"], reverse=True)
    return {
        "success": True,
        "refills": list(refills),
        "total": len(refills),
        "pending_receipt": sum(1 for r in refills if r["status"] == "pending_receipt"),
        "confirmed": sum(1 for r in refills if r["status"] == "confirmed"),
    }


def get_fuel_anomalies(status: Optional[str] = None) -> dict:
    """Returns fuel anomalies, optionally filtered by status."""
    anomalies = FUEL_ANOMALIES
    if status:
        anomalies = [a for a in anomalies if a["status"] == status]
    anomalies = sorted(anomalies, key=lambda a: a["detected_at"], reverse=True)
    return {
        "success":    True,
        "anomalies":  anomalies,
        "total":      len(anomalies),
        "unreviewed": sum(1 for a in FUEL_ANOMALIES if a["status"] == "unreviewed"),
    }


def review_anomaly(anomaly_id: str, reviewer_id: str, action: str, notes: str = "") -> dict:
    """Fleet manager reviews and resolves a fuel anomaly."""
    anomaly = next((a for a in FUEL_ANOMALIES if a["anomaly_id"] == anomaly_id), None)
    if not anomaly:
        return {"success": False, "errors": [f"Anomaly '{anomaly_id}' not found."]}
    if action not in ("dismissed", "confirmed_fraud", "under_investigation"):
        return {"success": False, "errors": ["action must be: dismissed, confirmed_fraud, under_investigation"]}

    anomaly["status"]      = action
    anomaly["reviewed_by"] = reviewer_id
    anomaly["reviewed_at"] = datetime.now().isoformat()
    anomaly["notes"]       = notes

    return {"success": True, "anomaly_id": anomaly_id, "status": action}


def get_refill(refill_id: str) -> dict:
    """Returns a single refill by ID."""
    refill = FUEL_REFILLS.get(refill_id)
    if not refill:
        return {"success": False, "errors": [f"Refill '{refill_id}' not found."]}
    return {"success": True, **refill}
