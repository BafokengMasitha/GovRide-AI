"""
billing_service/models.py
--------------------------
All Pydantic models, enums, and rate tables for the Billing Service.

Design reference:
  "The Billing Service is responsible for calculating ministry trip charges
   and payments owed to Basotho private vehicle providers using a standardized
   Cost-Per-Kilometer (CPK) model."

CPK Rates (LSL per km):
  Derived from Lesotho fuel costs (diesel ~M15.54/L, petrol ~M15.20/L avg)
  plus vehicle wear, maintenance, and operational overhead.
  Provider rates = government rates × 1.4 (40% markup covers private owner
  profit, insurance, and availability premium — consistent with Southern
  African NGO/government private vehicle hire practice).

Fiscal year:
  Lesotho government fiscal year runs April–March.
  e.g. "2025/26" = April 2025 to March 2026.
"""

from pydantic import BaseModel, Field
from typing import Optional
from enum import Enum
from datetime import datetime


# ===========================================================================
# ENUMS
# ===========================================================================

class BillingCategory(str, Enum):
    """
    Whether the trip used a government-owned vehicle or a private provider.
    Design reference: "Identify billing category: Government / Private provider"
    """
    GOVERNMENT       = "government"
    PRIVATE_PROVIDER = "private_provider"


class DistanceMethod(str, Enum):
    """
    How the trip distance was determined.
    Priority: odometer > district_estimate (GPS not available in this system).
    """
    ODOMETER         = "odometer"          # end_km - start_km (most accurate)
    DISTRICT_ESTIMATE = "district_estimate" # district centroid distance × 1.3 road factor


# ===========================================================================
# CPK RATE TABLES
# ===========================================================================

# Government vehicle rates (LSL per km)
# Based on Lesotho fuel costs + wear, maintenance, and operational overhead
GOVERNMENT_RATES_LSL_PER_KM: dict[str, float] = {
    "sedan":   3.00,   # Petrol, ~8L/100km — fuel M1.22 + wear M1.78
    "suv":     3.50,   # Diesel, ~10L/100km — fuel M1.55 + wear M1.95
    "4x4":     4.50,   # Diesel, ~13L/100km — fuel M2.02 + wear M2.48
    "minibus": 5.00,   # Diesel, ~15L/100km — fuel M2.33 + wear M2.67
    "truck":   6.00,   # Diesel, ~18L/100km — fuel M2.80 + wear M3.20
}

# Private provider rates (LSL per km)
# Government rate × 1.4 — covers profit, insurance, and availability premium
PROVIDER_RATES_LSL_PER_KM: dict[str, float] = {
    vt: round(rate * 1.4, 2)
    for vt, rate in GOVERNMENT_RATES_LSL_PER_KM.items()
}

# Road factor applied to straight-line district centroid distance
# Accounts for Lesotho's winding mountain roads
DISTRICT_ROAD_FACTOR = 1.3

# District centroid distances from Maseru (km) — used for district estimate fallback
DISTRICT_DISTANCES_KM: dict[str, float] = {
    "maseru":      0.0,
    "leribe":     90.0,
    "berea":      40.0,
    "mafeteng":   70.0,
    "mohale's hoek": 105.0,
    "quthing":   155.0,
    "qacha's nek": 190.0,
    "mokhotlong": 200.0,
    "thaba-tseka": 130.0,
    "butha-buthe": 110.0,
}


# ===========================================================================
# BILLING RECORD MODEL
# ===========================================================================

class BillingRecord(BaseModel):
    """
    A single billing record generated after a trip is completed.

    Design reference:
      "Generate a billing record tied to a ministry or provider."
      "Tags each entry with: Ministry, Vehicle ID, Driver, Provider, Total cost"
      "Store billing records for audits and reporting"
    """
    billing_id:        str
    trip_id:           str
    ministry_id:       str

    # Parties
    employee_id:       str
    vehicle_id:        str
    vehicle_type:      str
    driver_id:         Optional[str]  = None
    is_private_provider: bool         = False

    # Route
    pickup_district:   Optional[str]  = None
    destination_district: Optional[str] = None
    district_route:    Optional[str]  = None   # "maseru → mokhotlong"

    # Distance
    start_km:          Optional[float] = None
    end_km:            Optional[float] = None
    distance_km:       float
    distance_method:   DistanceMethod

    # Cost
    rate_per_km:       float
    trip_cost_lsl:     float
    provider_payout_lsl: Optional[float] = None  # Only for private providers

    # Category
    category:          BillingCategory

    # Deluxe billing
    is_deluxe:         bool  = False   # True = Category A employee on deluxe vehicle
    deluxe_multiplier: float = 1.0     # 1.5 for deluxe, 1.0 for standard

    # Metadata
    billed_at:         datetime = Field(default_factory=datetime.now)
    fiscal_year:       str      = ""   # e.g. "2025/26"


# ===========================================================================
# BUDGET MODEL
# ===========================================================================

class MinistryBudget(BaseModel):
    """
    Ministry transport budget for a fiscal year.

    Lesotho fiscal year: April–March (e.g. "2025/26").
    Admin Manager enters the transport allocation for their ministry.
    System tracks cumulative spend against this budget.
    """
    ministry_id:      str
    fiscal_year:      str            # e.g. "2025/26"
    total_budget_lsl: float
    notes:            Optional[str]  = None
    set_by:           str            # Admin user ID
    set_at:           datetime       = Field(default_factory=datetime.now)


# ===========================================================================
# REQUEST / RESPONSE SCHEMAS
# ===========================================================================

class BillingProcessRequest(BaseModel):
    """
    Payload sent to POST /billing/process.
    Can be called automatically by fleet management on trip completion,
    or manually by the Fleet Manager entering odometer readings.
    """
    trip_id:            str
    ministry_id:        str
    vehicle_id:         str
    vehicle_type:       str
    driver_id:          Optional[str]   = None
    start_km:           Optional[float] = None
    end_km:             Optional[float] = None
    is_private_provider: bool           = False
    pickup_district:    Optional[str]   = None
    destination_district: Optional[str] = None


class BillingProcessResponse(BaseModel):
    """Response returned after billing is processed."""
    success:            bool
    billing_id:         str
    trip_id:            str
    distance_km:        float
    distance_method:    DistanceMethod
    rate_per_km:        float
    trip_cost_lsl:      float
    provider_payout_lsl: Optional[float] = None
    category:           BillingCategory
    message:            str


class BudgetSetRequest(BaseModel):
    """Payload to set a ministry's transport budget."""
    fiscal_year:      str
    total_budget_lsl: float
    notes:            Optional[str] = None
    set_by:           str