"""
ai_demand_forecasting/models.py
--------------------------------
Pydantic request/response models for the AI Intelligence Module.

Covers:
  - Demand Shortage Forecasting (LSTM/MLP-style hybrid via GBR + rolling window)
  - Fuel Anomaly Detection (Isolation Forest + Z-Score)
  - Anomaly confirmation (admin feedback loop for retraining)
  - Shortage warnings + standby activation
  - Forecast acceptance workflow (admin manager → fleet manager)
  - AI dashboards (fleet manager + admin manager)
  - Training pipeline status
"""

from pydantic import BaseModel, Field, ConfigDict
from datetime import datetime, date
from typing import Optional
from enum import Enum

# Suppress Pydantic's protected-namespace warning for fields named model_*
class _NoProtectedNS(BaseModel):
    model_config = ConfigDict(protected_namespaces=())


# ── Shared enums ──────────────────────────────────────────────────────────────

class AnomalyLabel(str, Enum):
    UNCONFIRMED   = "unconfirmed"
    TRUE_ANOMALY  = "true_anomaly"   # Confirmed fraud/theft by admin
    FALSE_POSITIVE = "false_positive" # Legitimate (roadblock, etc.)


class TrainStatus(str, Enum):
    IDLE      = "idle"
    RUNNING   = "running"
    COMPLETED = "completed"
    FAILED    = "failed"


class SeverityLevel(str, Enum):
    NONE     = "none"
    LOW      = "low"
    MODERATE = "moderate"
    HIGH     = "high"
    CRITICAL = "critical"


class ForecastStatus(str, Enum):
    PENDING  = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


# ── Demand Forecasting ────────────────────────────────────────────────────────

class DemandForecastRequest(BaseModel):
    """Request a demand forecast for the next N days."""
    forecast_days: int = Field(default=7, ge=1, le=30,
                               description="Number of days to forecast ahead")
    ministry_id:   Optional[str] = Field(default=None,
                                         description="Optional ministry-level forecast")
    reference_date: Optional[date] = Field(default=None,
                                           description="Override today's date (for testing)")


class DailyForecast(BaseModel):
    """Single-day demand forecast with uncertainty."""
    date:              date
    predicted_demand:  float
    lower_bound:       float
    upper_bound:       float
    shortage_magnitude: float          # Sm = (Dpredicted + 1.96σ) - Cg; 0 if no shortage
    shortage_detected: bool
    private_vehicles_needed: int       # ceil(Sm) if shortage
    confidence:        float           # 0.0–1.0


class DemandForecastResponse(_NoProtectedNS):
    """7-day demand forecast with fleet capacity comparison."""
    generated_at:      datetime
    reference_date:    date
    forecast_days:     int
    ministry_id:       Optional[str]
    government_fleet_capacity: int
    daily_forecasts:   list[DailyForecast]
    total_shortage_days: int
    model_version:     str
    mape_last_eval:    Optional[float] = None


# ── Shortage Warnings + Standby Activation ───────────────────────────────────

class ShortageWarning(BaseModel):
    """A single shortage day extracted from the forecast."""
    date:                    date
    predicted_demand:        float
    private_vehicles_needed: int
    shortage_magnitude:      float
    severity:                SeverityLevel
    confidence:              float


class ShortageAlertResponse(_NoProtectedNS):
    """Summary of all shortage days in the latest forecast."""
    generated_at:     datetime
    total_shortage_days: int
    shortage_days:    list[ShortageWarning]
    fleet_capacity:   int
    model_version:    str
    action_required:  bool


class ShortageActivateRequest(BaseModel):
    """Fleet manager activates standby providers for specific shortage dates."""
    shortage_dates:     list[date] = Field(..., description="Dates to activate standby for")
    activated_by:       str = Field(..., description="Fleet manager user_id")
    notes:              Optional[str] = None


class ActivatedProvider(BaseModel):
    provider_id:   str
    name:          str
    vehicle_type:  str
    date_assigned: date


class ShortageActivateResponse(BaseModel):
    activated_providers: list[ActivatedProvider]
    dates_covered:       list[date]
    total_providers:     int
    message:             str
    activated_at:        datetime


# ── Forecast Acceptance Workflow ──────────────────────────────────────────────

class ForecastAcceptRequest(BaseModel):
    """Admin manager accepts demand forecast — triggers standby activation."""
    forecast_reference_date: date = Field(..., description="The ref date of the forecast to accept")
    ministry_id:             str
    accepted_by:             str = Field(..., description="Admin manager user_id")
    notes:                   Optional[str] = None


class ForecastRejectRequest(BaseModel):
    forecast_reference_date: date
    ministry_id:             str
    rejected_by:             str
    reason:                  Optional[str] = None


class ForecastAcceptResponse(BaseModel):
    ministry_id:         str
    forecast_date:       date
    status:              ForecastStatus
    shortage_days:       int
    standby_notified:    bool
    fleet_manager_notified: bool
    message:             str
    processed_at:        datetime


# ── Manual Run Check ──────────────────────────────────────────────────────────

class ManualCheckRequest(BaseModel):
    """Fleet manager manually triggers a forecast + shortage check."""
    requested_by:  str = Field(..., description="Fleet manager user_id")
    forecast_days: int = Field(default=7, ge=1, le=30)
    ministry_id:   Optional[str] = None
    notes:         Optional[str] = None


class ManualCheckResponse(BaseModel):
    requested_by:        str
    forecast:            DemandForecastResponse
    shortage_warnings:   list[ShortageWarning]
    total_shortage_days: int
    action_required:     bool
    checked_at:          datetime
    message:             str


# ── Fuel Anomaly Detection ────────────────────────────────────────────────────

class FuelAnomalyRequest(BaseModel):
    """Check a completed trip for fuel anomaly."""
    trip_id:          str
    vehicle_id:       str
    vehicle_type:     str
    distance_km:      float = Field(ge=0)
    terrain_difficulty_score: float = Field(ge=0.0, le=1.0, default=0.3)
    road_type:        Optional[str]  = None
    elevation_gain_m: Optional[float] = None
    trip_cost_lsl:    float = Field(ge=0)
    rate_per_km:      float = Field(ge=0)


class FuelAnomalyResponse(_NoProtectedNS):
    """Result of fuel anomaly check for a single trip."""
    trip_id:           str
    vehicle_id:        str
    anomaly_detected:  bool
    anomaly_score:     float
    z_score:           float
    expected_fuel_lsl: float
    actual_fuel_lsl:   float
    discrepancy_pct:   float
    severity:          str
    label:             AnomalyLabel
    explanation:       str
    checked_at:        datetime
    model_version:     str


class AnomalyConfirmRequest(BaseModel):
    """Admin confirms or dismisses a flagged anomaly."""
    trip_id:    str
    label:      AnomalyLabel
    confirmed_by: str
    notes:      Optional[str] = None


class AnomalyConfirmResponse(BaseModel):
    trip_id:    str
    label:      AnomalyLabel
    message:    str


class FuelAnomalyDashboardItem(_NoProtectedNS):
    """Single anomaly entry for dashboard display."""
    prediction_id:     str
    trip_id:           Optional[str]
    anomaly_score:     Optional[float]
    z_score:           Optional[float]
    severity:          Optional[str]
    label:             str
    expected_lsl:      Optional[float]
    actual_lsl:        Optional[float]
    discrepancy_pct:   Optional[float]
    explanation:       Optional[str]
    model_version:     Optional[str]
    detected_at:       datetime
    confirmed:         bool
    confirmed_by:      Optional[str]
    confirmed_at:      Optional[datetime]


# ── AI Dashboards ─────────────────────────────────────────────────────────────

class AnomalySummary(BaseModel):
    total_detected:    int
    confirmed_fraud:   int
    false_positives:   int
    pending_review:    int
    avg_discrepancy_pct: float
    severe_count:      int


class DemandSummary(BaseModel):
    latest_forecast_date:  Optional[date]
    total_shortage_days:   int
    max_vehicles_needed:   int
    avg_confidence:        float
    trend:                 str   # "increasing" | "stable" | "decreasing"


class AIDashboardFleetManager(_NoProtectedNS):
    """Aggregated AI intelligence for the fleet manager view."""
    generated_at:            datetime
    fleet_capacity:          int
    model_status:            str           # "ready" | "not_trained"
    demand_summary:          DemandSummary
    anomaly_summary:         AnomalySummary
    recent_anomalies:        list[FuelAnomalyDashboardItem]
    upcoming_shortage_days:  list[ShortageWarning]
    last_trained_at:         Optional[datetime]
    demand_model_version:    Optional[str]
    anomaly_model_version:   Optional[str]
    demand_mape:             Optional[float]


class MinistryForecastSummary(BaseModel):
    ministry_id:   str
    ministry_name: Optional[str]
    shortage_days: int
    max_vehicles_needed: int
    forecast_status: ForecastStatus
    latest_forecast_date: Optional[date]


class AIDashboardAdminManager(_NoProtectedNS):
    """Ministry-scoped AI intelligence for admin manager view."""
    generated_at:        datetime
    ministry_id:         str
    ministry_name:       Optional[str]
    forecast_summary:    MinistryForecastSummary
    upcoming_shortages:  list[ShortageWarning]
    anomaly_summary:     AnomalySummary
    recent_anomalies:    list[FuelAnomalyDashboardItem]
    pending_action:      bool
    forecast_status:     ForecastStatus
    model_version:       Optional[str]


# ── Training Pipeline ─────────────────────────────────────────────────────────

class TrainRequest(BaseModel):
    """Trigger manual retraining (admin / scheduled job)."""
    model:  str = Field(default="both",
                        description="'demand', 'anomaly', or 'both'")
    reason: Optional[str] = None


class TrainResponse(_NoProtectedNS):
    status:     TrainStatus
    model:      str
    started_at: datetime
    message:    str


class TrainStatusResponse(_NoProtectedNS):
    """Poll the status of an in-progress training job."""
    status:     TrainStatus
    model:      str
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    message:    str
    result:     Optional[dict] = None


class ModelHealthResponse(_NoProtectedNS):
    """Health + metadata for each loaded model."""
    demand_model_loaded:   bool
    demand_model_version:  Optional[str]
    demand_mape:           Optional[float]
    anomaly_model_loaded:  bool
    anomaly_model_version: Optional[str]
    anomaly_contamination: Optional[float]
    last_trained_at:       Optional[datetime]
    training_rows_demand:  Optional[int]
    training_rows_anomaly: Optional[int]
