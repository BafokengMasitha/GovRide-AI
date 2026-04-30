"""
ai_demand_forecasting/api/ai_api.py
------------------------------------
REST API for the GovRide AI Intelligence Module.

Endpoints:
  GET  /ai/health                       — model status + metadata
  POST /ai/forecast/demand              — predict demand for next N days
  GET  /ai/forecast/demand/latest       — cached latest forecast
  POST /ai/run-check                    — fleet manager manual forecast run
  POST /ai/anomaly/detect               — score a trip for fuel anomaly
  POST /ai/anomaly/confirm              — admin confirms/dismisses anomaly flag
  GET  /ai/anomaly/history              — paginated anomaly history
  GET  /ai/anomaly/pending              — unconfirmed anomalies awaiting review
  GET  /ai/shortage/warnings            — current shortage warnings from latest forecast
  POST /ai/shortage/activate-standby    — fleet manager activates standby providers
  POST /ai/forecast/accept              — admin manager accepts demand forecast
  POST /ai/forecast/reject              — admin manager rejects demand forecast
  GET  /ai/dashboard/fleet-manager      — fleet manager AI dashboard
  GET  /ai/dashboard/admin/{ministry}   — admin manager AI dashboard
  POST /ai/train                        — trigger model retraining (admin)
  GET  /ai/train/status                 — poll training job status
"""

import logging
from datetime import datetime, date, timedelta
from typing import Optional
import math

from fastapi import APIRouter, HTTPException, BackgroundTasks, Query, Header

from ai_demand_forecasting.models import (
    DemandForecastRequest, DemandForecastResponse, DailyForecast,
    FuelAnomalyRequest, FuelAnomalyResponse,
    AnomalyConfirmRequest, AnomalyConfirmResponse, AnomalyLabel,
    TrainRequest, TrainResponse, TrainStatus, TrainStatusResponse,
    ModelHealthResponse,
    ShortageWarning, ShortageAlertResponse, SeverityLevel,
    ShortageActivateRequest, ShortageActivateResponse, ActivatedProvider,
    ForecastAcceptRequest, ForecastRejectRequest, ForecastAcceptResponse, ForecastStatus,
    ManualCheckRequest, ManualCheckResponse,
    FuelAnomalyDashboardItem,
    AnomalySummary, DemandSummary,
    AIDashboardFleetManager, AIDashboardAdminManager,
    MinistryForecastSummary,
)

log = logging.getLogger("govride.ai.api")

router = APIRouter(prefix="/ai", tags=["AI Intelligence Module"])


# ── lazy engine imports (avoid circular at startup) ───────────────────────────
def _get_forecaster():
    from ai_demand_forecasting.engines.demand_forecasting_engine import get_forecaster
    return get_forecaster()

def _get_detector():
    from ai_demand_forecasting.engines.fuel_anomaly_engine import get_detector
    return get_detector()


# ── module-level state ────────────────────────────────────────────────────────
_latest_forecast_cache: Optional[DemandForecastResponse] = None
_training_status = {
    "status": TrainStatus.IDLE,
    "model": "both",
    "started_at": None,
    "completed_at": None,
    "message": "No training run yet.",
    "result": None,
}

# Tracks which forecast dates have been accepted/rejected per ministry
# key: (ministry_id, ref_date_iso) → ForecastStatus
_forecast_decisions: dict[tuple, ForecastStatus] = {}


# ══════════════════════════════════════════════════════════════════════════════
# HEALTH
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/health", response_model=ModelHealthResponse,
            summary="AI module health and model metadata")
def ai_health():
    forecaster = _get_forecaster()
    detector   = _get_detector()

    d_meta = forecaster.meta if forecaster._loaded else {}
    a_meta = detector.meta   if detector._loaded   else {}

    last_trained = None
    for m in [d_meta, a_meta]:
        t = m.get("trained_at")
        if t:
            try:
                ts = datetime.fromisoformat(t)
                if last_trained is None or ts > last_trained:
                    last_trained = ts
            except Exception:
                pass

    return ModelHealthResponse(
        demand_model_loaded   = forecaster._loaded,
        demand_model_version  = d_meta.get("model_version"),
        demand_mape           = d_meta.get("cv_mape"),
        anomaly_model_loaded  = detector._loaded,
        anomaly_model_version = a_meta.get("model_version"),
        anomaly_contamination = a_meta.get("contamination"),
        last_trained_at       = last_trained,
        training_rows_demand  = d_meta.get("training_rows"),
        training_rows_anomaly = a_meta.get("training_rows"),
    )


# ══════════════════════════════════════════════════════════════════════════════
# DEMAND FORECASTING
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/forecast/demand", response_model=DemandForecastResponse,
             summary="Predict fleet demand for the next N days")
def forecast_demand(body: DemandForecastRequest):
    """
    Generates a day-by-day demand forecast.
    If `shortage_detected = true` for any day, the fleet manager should activate
    standby providers via POST /ai/shortage/activate-standby.
    """
    global _latest_forecast_cache

    forecaster = _get_forecaster()
    if not forecaster._loaded:
        raise HTTPException(
            status_code=503,
            detail="Demand model not loaded. Run POST /ai/train first."
        )
    try:
        fleet = _get_fleet_capacity()
        ref   = body.reference_date or date.today()
        raw   = forecaster.predict(
            forecast_days=body.forecast_days,
            government_fleet=fleet,
            reference_date=ref,
            ministry_id=body.ministry_id,
        )
        daily_forecasts = [
            DailyForecast(
                date=r["date"],
                predicted_demand=r["predicted_demand"],
                lower_bound=r["lower_bound"],
                upper_bound=r["upper_bound"],
                shortage_magnitude=r["shortage_magnitude"],
                shortage_detected=r["shortage_detected"],
                private_vehicles_needed=r["private_vehicles_needed"],
                confidence=r["confidence"],
            )
            for r in raw
        ]
        response = DemandForecastResponse(
            generated_at=datetime.now(),
            reference_date=ref,
            forecast_days=body.forecast_days,
            ministry_id=body.ministry_id,
            government_fleet_capacity=fleet,
            daily_forecasts=daily_forecasts,
            total_shortage_days=sum(1 for d in daily_forecasts if d.shortage_detected),
            model_version=forecaster.meta.get("model_version", "unknown"),
            mape_last_eval=forecaster.meta.get("cv_mape"),
        )
        _latest_forecast_cache = response

        # Auto-notify relevant admin managers if shortages detected
        shortage_days = [d for d in daily_forecasts if d.shortage_detected]
        if shortage_days:
            _notify_admin_managers_of_shortage(response, shortage_days)

        return response
    except Exception as exc:
        log.error(f"[AI API] forecast_demand failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/forecast/demand/latest", response_model=DemandForecastResponse,
            summary="Return the most recently generated forecast")
def get_latest_forecast():
    if _latest_forecast_cache is None:
        raise HTTPException(
            status_code=404,
            detail="No forecast generated yet. Call POST /ai/forecast/demand first."
        )
    return _latest_forecast_cache


# ══════════════════════════════════════════════════════════════════════════════
# MANUAL RUN CHECK (Fleet Manager)
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/run-check", response_model=ManualCheckResponse,
             summary="Fleet manager manual forecast + shortage check")
def manual_run_check(body: ManualCheckRequest):
    """
    Fleet manager can manually trigger a fresh forecast run at any time.
    Returns forecast + extracted shortage warnings in one response.
    """
    global _latest_forecast_cache

    forecaster = _get_forecaster()
    if not forecaster._loaded:
        raise HTTPException(
            status_code=503,
            detail="Demand model not loaded. Run POST /ai/train first."
        )
    try:
        fleet = _get_fleet_capacity()
        ref   = date.today()
        raw   = forecaster.predict(
            forecast_days=body.forecast_days,
            government_fleet=fleet,
            reference_date=ref,
            ministry_id=body.ministry_id,
        )
        daily_forecasts = [
            DailyForecast(
                date=r["date"], predicted_demand=r["predicted_demand"],
                lower_bound=r["lower_bound"], upper_bound=r["upper_bound"],
                shortage_magnitude=r["shortage_magnitude"],
                shortage_detected=r["shortage_detected"],
                private_vehicles_needed=r["private_vehicles_needed"],
                confidence=r["confidence"],
            ) for r in raw
        ]
        forecast_resp = DemandForecastResponse(
            generated_at=datetime.now(), reference_date=ref,
            forecast_days=body.forecast_days, ministry_id=body.ministry_id,
            government_fleet_capacity=fleet, daily_forecasts=daily_forecasts,
            total_shortage_days=sum(1 for d in daily_forecasts if d.shortage_detected),
            model_version=forecaster.meta.get("model_version", "unknown"),
            mape_last_eval=forecaster.meta.get("cv_mape"),
        )
        _latest_forecast_cache = forecast_resp

        shortage_warnings = _extract_shortage_warnings(daily_forecasts)
        action_required   = len(shortage_warnings) > 0

        log.info(f"[AI API] Manual check by {body.requested_by}: "
                 f"{len(shortage_warnings)} shortage days detected")

        return ManualCheckResponse(
            requested_by=body.requested_by,
            forecast=forecast_resp,
            shortage_warnings=shortage_warnings,
            total_shortage_days=len(shortage_warnings),
            action_required=action_required,
            checked_at=datetime.now(),
            message=(
                f"Check complete. {len(shortage_warnings)} shortage day(s) detected "
                f"over the next {body.forecast_days} days."
                if shortage_warnings
                else f"No shortages predicted over the next {body.forecast_days} days."
            ),
        )
    except Exception as exc:
        log.error(f"[AI API] manual_run_check failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# ══════════════════════════════════════════════════════════════════════════════
# SHORTAGE WARNINGS + STANDBY ACTIVATION
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/shortage/warnings", response_model=ShortageAlertResponse,
            summary="Get shortage warnings from the latest forecast")
def get_shortage_warnings():
    if _latest_forecast_cache is None:
        raise HTTPException(
            status_code=404,
            detail="No forecast available. Call POST /ai/forecast/demand or POST /ai/run-check first."
        )
    fc   = _latest_forecast_cache
    days = _extract_shortage_warnings(fc.daily_forecasts)
    return ShortageAlertResponse(
        generated_at=fc.generated_at,
        total_shortage_days=len(days),
        shortage_days=days,
        fleet_capacity=fc.government_fleet_capacity,
        model_version=fc.model_version,
        action_required=len(days) > 0,
    )


@router.post("/shortage/activate-standby", response_model=ShortageActivateResponse,
             summary="Fleet manager activates standby providers for shortage dates")
def activate_standby(body: ShortageActivateRequest):
    """
    Fleet manager confirms shortage dates and activates available standby providers.
    Notifies activated providers and logs the action.
    """
    try:
        providers    = _get_available_standby_providers()
        activated    = []
        dates_sorted = sorted(body.shortage_dates)

        for i, shortage_date in enumerate(dates_sorted):
            if i < len(providers):
                p = providers[i]
                activated.append(ActivatedProvider(
                    provider_id=p.get("provider_id", f"SP{i+1:03d}"),
                    name=p.get("name", f"Standby Provider {i+1}"),
                    vehicle_type=p.get("vehicle_type", "sedan"),
                    date_assigned=shortage_date,
                ))
                _notify_standby_provider(p, shortage_date)

        # Notify the activating fleet manager
        _notify_fleet_manager_activation(body.activated_by, activated, dates_sorted)

        log.info(f"[AI API] Standby activated by {body.activated_by}: "
                 f"{len(activated)} providers for {len(dates_sorted)} shortage dates")

        return ShortageActivateResponse(
            activated_providers=activated,
            dates_covered=dates_sorted,
            total_providers=len(activated),
            message=(
                f"{len(activated)} standby provider(s) activated for "
                f"{len(dates_sorted)} shortage date(s). Providers have been notified."
            ),
            activated_at=datetime.now(),
        )
    except Exception as exc:
        log.error(f"[AI API] activate_standby failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# ══════════════════════════════════════════════════════════════════════════════
# FORECAST ACCEPTANCE WORKFLOW (Admin Manager)
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/forecast/accept", response_model=ForecastAcceptResponse,
             summary="Admin manager accepts demand forecast → triggers standby")
def accept_forecast(body: ForecastAcceptRequest):
    """
    Admin manager reviews the demand forecast for their ministry and accepts it.
    Acceptance triggers: standby pool activation notification to fleet manager.
    """
    global _forecast_decisions

    key = (body.ministry_id, body.forecast_reference_date.isoformat())
    _forecast_decisions[key] = ForecastStatus.ACCEPTED

    # Pull shortage days from latest forecast relevant to this ministry
    shortage_days = 0
    if _latest_forecast_cache:
        shortage_days = sum(
            1 for d in _latest_forecast_cache.daily_forecasts if d.shortage_detected
        )

    # Notify fleet manager to proceed with standby activation
    fleet_notified = _notify_fleet_manager_forecast_accepted(
        body.ministry_id, body.forecast_reference_date, shortage_days, body.accepted_by
    )

    log.info(f"[AI API] Forecast accepted by {body.accepted_by} for {body.ministry_id} "
             f"on {body.forecast_reference_date}: {shortage_days} shortage days")

    return ForecastAcceptResponse(
        ministry_id=body.ministry_id,
        forecast_date=body.forecast_reference_date,
        status=ForecastStatus.ACCEPTED,
        shortage_days=shortage_days,
        standby_notified=True,
        fleet_manager_notified=fleet_notified,
        message=(
            f"Forecast accepted for {body.ministry_id}. "
            f"Fleet manager notified to activate standby providers for "
            f"{shortage_days} shortage day(s)."
        ),
        processed_at=datetime.now(),
    )


@router.post("/forecast/reject", response_model=ForecastAcceptResponse,
             summary="Admin manager rejects demand forecast")
def reject_forecast(body: ForecastRejectRequest):
    global _forecast_decisions
    key = (body.ministry_id, body.forecast_reference_date.isoformat())
    _forecast_decisions[key] = ForecastStatus.REJECTED

    log.info(f"[AI API] Forecast rejected by {body.rejected_by} for {body.ministry_id}: "
             f"{body.reason or 'no reason given'}")

    return ForecastAcceptResponse(
        ministry_id=body.ministry_id,
        forecast_date=body.forecast_reference_date,
        status=ForecastStatus.REJECTED,
        shortage_days=0,
        standby_notified=False,
        fleet_manager_notified=False,
        message=(
            f"Forecast rejected for {body.ministry_id}. "
            f"Reason: {body.reason or 'Not specified'}. No standby activation."
        ),
        processed_at=datetime.now(),
    )


# ══════════════════════════════════════════════════════════════════════════════
# FUEL ANOMALY DETECTION
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/anomaly/detect", response_model=FuelAnomalyResponse,
             summary="Score a completed trip for fuel anomaly")
def detect_anomaly(body: FuelAnomalyRequest):
    """
    Uses Isolation Forest + Z-Score to check if a trip's fuel cost is anomalous.
    Called by the Billing Service upon trip completion.
    If anomaly detected, fleet manager is notified automatically.
    """
    detector = _get_detector()
    if not detector._loaded:
        raise HTTPException(
            status_code=503,
            detail="Anomaly model not loaded. Run POST /ai/train first."
        )
    try:
        result = detector.detect(
            trip_id=body.trip_id,
            vehicle_id=body.vehicle_id,
            vehicle_type=body.vehicle_type,
            distance_km=body.distance_km,
            terrain_difficulty_score=body.terrain_difficulty_score,
            trip_cost_lsl=body.trip_cost_lsl,
            rate_per_km=body.rate_per_km,
            road_type=body.road_type,
            elevation_gain_m=body.elevation_gain_m,
        )
        if result["anomaly_detected"]:
            _persist_anomaly_flag(result)
            _notify_fleet_manager_anomaly(result)

        return FuelAnomalyResponse(**result)
    except Exception as exc:
        log.error(f"[AI API] detect_anomaly failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/anomaly/confirm", response_model=AnomalyConfirmResponse,
             summary="Admin confirms or dismisses a fuel anomaly flag")
def confirm_anomaly(body: AnomalyConfirmRequest):
    """
    Admin feedback loop for retraining. TRUE_ANOMALY = confirmed fraud/theft.
    FALSE_POSITIVE = legitimate event (roadblock, idle, etc.).
    """
    try:
        _persist_anomaly_confirmation(body)
        label_str = body.label.value.replace("_", " ").title()
        return AnomalyConfirmResponse(
            trip_id=body.trip_id,
            label=body.label,
            message=(
                f"Anomaly for trip {body.trip_id} confirmed as {label_str} "
                f"by {body.confirmed_by}. Label stored for next retraining cycle."
            )
        )
    except Exception as exc:
        log.error(f"[AI API] confirm_anomaly failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/anomaly/history", summary="Paginated fuel anomaly history")
def anomaly_history(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    severity: Optional[str] = Query(default=None),
    confirmed_only: bool = Query(default=False),
):
    """Returns paginated list of all detected fuel anomalies."""
    try:
        items, total = _load_anomaly_history(
            page=page, page_size=page_size,
            severity=severity, confirmed_only=confirmed_only,
        )
        return {
            "page": page,
            "page_size": page_size,
            "total": total,
            "pages": math.ceil(total / page_size) if total else 0,
            "items": items,
        }
    except Exception as exc:
        log.error(f"[AI API] anomaly_history failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/anomaly/pending", summary="Unconfirmed anomalies awaiting review")
def anomaly_pending():
    """Returns all detected anomalies that haven't been confirmed or dismissed yet."""
    try:
        items, total = _load_anomaly_history(confirmed_only=False, unconfirmed_only=True)
        return {"total_pending": total, "items": items}
    except Exception as exc:
        log.error(f"[AI API] anomaly_pending failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# ══════════════════════════════════════════════════════════════════════════════
# AI DASHBOARDS
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/dashboard/fleet-manager", response_model=AIDashboardFleetManager,
            summary="Fleet manager AI intelligence dashboard")
def fleet_manager_dashboard():
    """
    Aggregated AI overview for the fleet manager:
    - Latest demand forecast summary
    - Upcoming shortage days
    - Fuel anomaly summary + recent flagged trips
    - Model health metadata
    """
    try:
        forecaster = _get_forecaster()
        detector   = _get_detector()
        fleet      = _get_fleet_capacity()

        model_status = "ready" if (forecaster._loaded and detector._loaded) else "not_trained"

        # Demand summary
        demand_sum = _build_demand_summary()

        # Shortage warnings from latest forecast
        upcoming_shortages: list[ShortageWarning] = []
        if _latest_forecast_cache:
            upcoming_shortages = _extract_shortage_warnings(
                _latest_forecast_cache.daily_forecasts
            )

        # Anomaly summary + recent items
        anomaly_sum, recent_anomalies = _build_anomaly_summary(limit=5)

        d_meta = forecaster.meta if forecaster._loaded else {}
        a_meta = detector.meta   if detector._loaded   else {}
        last_trained = None
        for m in [d_meta, a_meta]:
            t = m.get("trained_at")
            if t:
                try:
                    ts = datetime.fromisoformat(t)
                    if last_trained is None or ts > last_trained:
                        last_trained = ts
                except Exception:
                    pass

        return AIDashboardFleetManager(
            generated_at=datetime.now(),
            fleet_capacity=fleet,
            model_status=model_status,
            demand_summary=demand_sum,
            anomaly_summary=anomaly_sum,
            recent_anomalies=recent_anomalies,
            upcoming_shortage_days=upcoming_shortages,
            last_trained_at=last_trained,
            demand_model_version=d_meta.get("model_version"),
            anomaly_model_version=a_meta.get("model_version"),
            demand_mape=d_meta.get("cv_mape"),
        )
    except Exception as exc:
        log.error(f"[AI API] fleet_manager_dashboard failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/dashboard/admin/{ministry_id}", response_model=AIDashboardAdminManager,
            summary="Admin manager AI intelligence dashboard (ministry-scoped)")
def admin_manager_dashboard(ministry_id: str):
    """
    Ministry-specific AI view for admin managers:
    - Forecast summary for their ministry
    - Upcoming shortages relevant to their ministry
    - Anomaly activity in their ministry
    - Pending forecast decision (accept/reject)
    """
    try:
        forecaster = _get_forecaster()
        ministry_name = _get_ministry_name(ministry_id)

        # Run a ministry-scoped forecast for summary if model is loaded
        upcoming_shortages: list[ShortageWarning] = []
        forecast_status = ForecastStatus.PENDING
        shortage_days   = 0
        max_vehicles    = 0
        latest_ref_date = None
        model_version   = forecaster.meta.get("model_version") if forecaster._loaded else None

        if forecaster._loaded:
            fleet = _get_fleet_capacity()
            try:
                raw = forecaster.predict(
                    forecast_days=7,
                    government_fleet=fleet,
                    reference_date=date.today(),
                    ministry_id=ministry_id,
                )
                daily = [
                    DailyForecast(
                        date=r["date"], predicted_demand=r["predicted_demand"],
                        lower_bound=r["lower_bound"], upper_bound=r["upper_bound"],
                        shortage_magnitude=r["shortage_magnitude"],
                        shortage_detected=r["shortage_detected"],
                        private_vehicles_needed=r["private_vehicles_needed"],
                        confidence=r["confidence"],
                    ) for r in raw
                ]
                upcoming_shortages = _extract_shortage_warnings(daily)
                shortage_days = len(upcoming_shortages)
                max_vehicles  = max((w.private_vehicles_needed for w in upcoming_shortages), default=0)
                latest_ref_date = date.today()
            except Exception as e:
                log.warning(f"[AI API] Ministry forecast failed for {ministry_id}: {e}")

        # Check if admin has already made a decision on today's forecast
        key = (ministry_id, date.today().isoformat())
        forecast_status = _forecast_decisions.get(key, ForecastStatus.PENDING)

        forecast_sum = MinistryForecastSummary(
            ministry_id=ministry_id,
            ministry_name=ministry_name,
            shortage_days=shortage_days,
            max_vehicles_needed=max_vehicles,
            forecast_status=forecast_status,
            latest_forecast_date=latest_ref_date,
        )

        # Anomaly summary for ministry's trips
        anomaly_sum, recent_anomalies = _build_anomaly_summary(ministry_id=ministry_id, limit=5)

        return AIDashboardAdminManager(
            generated_at=datetime.now(),
            ministry_id=ministry_id,
            ministry_name=ministry_name,
            forecast_summary=forecast_sum,
            upcoming_shortages=upcoming_shortages,
            anomaly_summary=anomaly_sum,
            recent_anomalies=recent_anomalies,
            pending_action=(forecast_status == ForecastStatus.PENDING and shortage_days > 0),
            forecast_status=forecast_status,
            model_version=model_version,
        )
    except Exception as exc:
        log.error(f"[AI API] admin_manager_dashboard failed: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# ══════════════════════════════════════════════════════════════════════════════
# TRAINING
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/train", response_model=TrainResponse,
             summary="Trigger AI model retraining (admin only)")
def trigger_training(body: TrainRequest, background_tasks: BackgroundTasks):
    global _training_status
    _training_status = {
        "status": TrainStatus.RUNNING,
        "model": body.model,
        "started_at": datetime.now(),
        "completed_at": None,
        "message": f"Retraining {body.model} model(s)...",
        "result": None,
    }
    background_tasks.add_task(_run_training_background, body.model)
    return TrainResponse(
        status=TrainStatus.RUNNING,
        model=body.model,
        started_at=datetime.now(),
        message=(
            f"Training started for model='{body.model}'. "
            f"Poll GET /ai/train/status to check progress. "
            f"Reason: {body.reason or 'manual trigger'}"
        )
    )


@router.get("/train/status", response_model=TrainStatusResponse,
            summary="Poll the status of the latest training job")
def training_status():
    ts = _training_status
    return TrainStatusResponse(
        status=ts["status"],
        model=ts["model"],
        started_at=ts.get("started_at"),
        completed_at=ts.get("completed_at"),
        message=ts["message"],
        result=ts.get("result"),
    )


def _run_training_background(model: str):
    global _training_status, _latest_forecast_cache
    try:
        from ai_demand_forecasting.engines.training_pipeline import run_pipeline
        result = run_pipeline(model=model)
        _training_status["status"]       = TrainStatus.COMPLETED
        _training_status["completed_at"] = datetime.now()
        _training_status["message"]      = f"Training complete."
        _training_status["result"]       = result

        _latest_forecast_cache = None   # invalidate stale cache
        _get_forecaster().load()
        _get_detector().load()
        log.info("[AI API] Models reloaded after training.")
    except Exception as exc:
        _training_status["status"]       = TrainStatus.FAILED
        _training_status["completed_at"] = datetime.now()
        _training_status["message"]      = str(exc)
        log.error(f"[AI API] Background training failed: {exc}", exc_info=True)


# ══════════════════════════════════════════════════════════════════════════════
# HELPERS — DB
# ══════════════════════════════════════════════════════════════════════════════

def _get_fleet_capacity() -> int:
    try:
        from database.schema import SessionLocal, Vehicle
        db    = SessionLocal()
        count = db.query(Vehicle).filter(Vehicle.current_status == "available").count()
        db.close()
        return max(count, 1)
    except Exception:
        return 100


def _get_ministry_name(ministry_id: str) -> Optional[str]:
    try:
        from database.schema import SessionLocal, Ministry
        db   = SessionLocal()
        row  = db.query(Ministry).filter(Ministry.ministry_id == ministry_id).first()
        name = row.ministry_name if row else None
        db.close()
        return name
    except Exception:
        return None


def _get_fleet_manager_ids() -> list[str]:
    try:
        from database.schema import SessionLocal, User
        db   = SessionLocal()
        rows = db.query(User.user_id).filter(User.role == "fleet_manager").all()
        db.close()
        return [r.user_id for r in rows]
    except Exception:
        return []


def _get_admin_manager_ids_for_ministry(ministry_id: str) -> list[str]:
    try:
        from database.schema import SessionLocal, User
        db   = SessionLocal()
        rows = db.query(User.user_id).filter(
            User.role == "admin_manager",
            User.ministry_id == ministry_id,
        ).all()
        db.close()
        return [r.user_id for r in rows]
    except Exception:
        return []


def _get_all_ministry_ids() -> list[str]:
    try:
        from database.schema import SessionLocal, Ministry
        db   = SessionLocal()
        rows = db.query(Ministry.ministry_id).all()
        db.close()
        return [r.ministry_id for r in rows]
    except Exception:
        return []


def _get_available_standby_providers() -> list[dict]:
    try:
        from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS
        available = [
            {"provider_id": p.provider_id, "name": p.name, "vehicle_type": str(p.vehicle_type)}
            for p in STANDBY_PROVIDERS
            if p.is_available
        ]
        return available
    except Exception:
        return []


def _persist_anomaly_flag(result: dict):
    try:
        from database.schema import SessionLocal, AIPrediction
        db   = SessionLocal()
        pred = AIPrediction(
            prediction_type="fuel_anomaly",
            trip_id=result["trip_id"],
            z_score=result["z_score"],
            anomaly_detected=result["anomaly_detected"],
            anomaly_severity=result["severity"],
            model_version=result["model_version"],
            extra_data={
                "anomaly_score":   result["anomaly_score"],
                "expected_lsl":    result["expected_fuel_lsl"],
                "actual_lsl":      result["actual_fuel_lsl"],
                "discrepancy_pct": result["discrepancy_pct"],
                "explanation":     result["explanation"],
                "vehicle_id":      result.get("vehicle_id"),
            },
        )
        db.add(pred)
        db.commit()
        db.close()
    except Exception as exc:
        log.warning(f"[AI API] Could not persist anomaly flag: {exc}")


def _persist_anomaly_confirmation(body: AnomalyConfirmRequest):
    try:
        from database.schema import SessionLocal, AIPrediction
        db   = SessionLocal()
        pred = db.query(AIPrediction).filter(
            AIPrediction.trip_id == body.trip_id,
            AIPrediction.prediction_type == "fuel_anomaly"
        ).first()
        if pred:
            pred.confirmed          = True
            pred.confirmation_label = body.label.value
            pred.confirmed_by       = body.confirmed_by
            pred.confirmed_at       = datetime.now()
            db.commit()
        db.close()
    except Exception as exc:
        log.warning(f"[AI API] Could not persist confirmation: {exc}")


def _load_anomaly_history(
    page: int = 1,
    page_size: int = 20,
    severity: Optional[str] = None,
    confirmed_only: bool = False,
    unconfirmed_only: bool = False,
    ministry_id: Optional[str] = None,
) -> tuple[list[FuelAnomalyDashboardItem], int]:
    try:
        from database.schema import SessionLocal, AIPrediction, TripRecord
        db = SessionLocal()
        q  = db.query(AIPrediction).filter(
            AIPrediction.prediction_type == "fuel_anomaly",
            AIPrediction.anomaly_detected == True,
        )
        if severity:
            q = q.filter(AIPrediction.anomaly_severity == severity)
        if confirmed_only:
            q = q.filter(AIPrediction.confirmed == True)
        if unconfirmed_only:
            q = q.filter(
                (AIPrediction.confirmed == None) | (AIPrediction.confirmed == False)
            )
        total  = q.count()
        offset = (page - 1) * page_size
        rows   = q.order_by(AIPrediction.created_at.desc()).offset(offset).limit(page_size).all()
        db.close()

        items = []
        for r in rows:
            extra = r.extra_data or {}
            items.append(FuelAnomalyDashboardItem(
                prediction_id=r.prediction_id,
                trip_id=r.trip_id,
                anomaly_score=extra.get("anomaly_score"),
                z_score=r.z_score,
                severity=r.anomaly_severity,
                label=r.confirmation_label or AnomalyLabel.UNCONFIRMED.value,
                expected_lsl=extra.get("expected_lsl"),
                actual_lsl=extra.get("actual_lsl"),
                discrepancy_pct=extra.get("discrepancy_pct"),
                explanation=extra.get("explanation"),
                model_version=r.model_version,
                detected_at=r.created_at,
                confirmed=bool(r.confirmed),
                confirmed_by=r.confirmed_by,
                confirmed_at=r.confirmed_at,
            ))
        return items, total
    except Exception as exc:
        log.warning(f"[AI API] Could not load anomaly history: {exc}")
        return [], 0


# ══════════════════════════════════════════════════════════════════════════════
# HELPERS — Domain Logic
# ══════════════════════════════════════════════════════════════════════════════

def _extract_shortage_warnings(daily_forecasts: list[DailyForecast]) -> list[ShortageWarning]:
    warnings = []
    for d in daily_forecasts:
        if not d.shortage_detected:
            continue
        sm = d.shortage_magnitude
        if sm > 20:
            sev = SeverityLevel.CRITICAL
        elif sm > 10:
            sev = SeverityLevel.HIGH
        elif sm > 5:
            sev = SeverityLevel.MODERATE
        else:
            sev = SeverityLevel.LOW
        warnings.append(ShortageWarning(
            date=d.date,
            predicted_demand=d.predicted_demand,
            private_vehicles_needed=d.private_vehicles_needed,
            shortage_magnitude=d.shortage_magnitude,
            severity=sev,
            confidence=d.confidence,
        ))
    return warnings


def _build_demand_summary() -> DemandSummary:
    if _latest_forecast_cache is None:
        return DemandSummary(
            latest_forecast_date=None,
            total_shortage_days=0,
            max_vehicles_needed=0,
            avg_confidence=0.0,
            trend="unknown",
        )
    fc      = _latest_forecast_cache
    demands = [d.predicted_demand for d in fc.daily_forecasts]
    conf    = [d.confidence for d in fc.daily_forecasts]
    max_v   = max((d.private_vehicles_needed for d in fc.daily_forecasts), default=0)

    if len(demands) >= 3:
        mid   = len(demands) // 2
        first = sum(demands[:mid]) / mid
        last  = sum(demands[mid:]) / (len(demands) - mid)
        if last > first * 1.05:
            trend = "increasing"
        elif last < first * 0.95:
            trend = "decreasing"
        else:
            trend = "stable"
    else:
        trend = "stable"

    return DemandSummary(
        latest_forecast_date=fc.reference_date,
        total_shortage_days=fc.total_shortage_days,
        max_vehicles_needed=max_v,
        avg_confidence=round(sum(conf) / len(conf), 3) if conf else 0.0,
        trend=trend,
    )


def _build_anomaly_summary(
    ministry_id: Optional[str] = None,
    limit: int = 5,
) -> tuple[AnomalySummary, list[FuelAnomalyDashboardItem]]:
    try:
        from database.schema import SessionLocal, AIPrediction
        db = SessionLocal()
        q  = db.query(AIPrediction).filter(
            AIPrediction.prediction_type == "fuel_anomaly",
            AIPrediction.anomaly_detected == True,
        )
        all_rows = q.order_by(AIPrediction.created_at.desc()).all()
        db.close()

        total      = len(all_rows)
        confirmed_fraud = sum(1 for r in all_rows if r.confirmation_label == "true_anomaly")
        false_pos  = sum(1 for r in all_rows if r.confirmation_label == "false_positive")
        pending    = sum(1 for r in all_rows if not r.confirmed)
        severe     = sum(1 for r in all_rows if r.anomaly_severity == "severe")
        discrepancies = [
            (r.extra_data or {}).get("discrepancy_pct", 0.0) for r in all_rows
        ]
        avg_disc   = round(sum(discrepancies) / len(discrepancies), 1) if discrepancies else 0.0

        summary = AnomalySummary(
            total_detected=total,
            confirmed_fraud=confirmed_fraud,
            false_positives=false_pos,
            pending_review=pending,
            avg_discrepancy_pct=avg_disc,
            severe_count=severe,
        )

        recent_items = []
        for r in all_rows[:limit]:
            extra = r.extra_data or {}
            recent_items.append(FuelAnomalyDashboardItem(
                prediction_id=r.prediction_id,
                trip_id=r.trip_id,
                anomaly_score=extra.get("anomaly_score"),
                z_score=r.z_score,
                severity=r.anomaly_severity,
                label=r.confirmation_label or AnomalyLabel.UNCONFIRMED.value,
                expected_lsl=extra.get("expected_lsl"),
                actual_lsl=extra.get("actual_lsl"),
                discrepancy_pct=extra.get("discrepancy_pct"),
                explanation=extra.get("explanation"),
                model_version=r.model_version,
                detected_at=r.created_at,
                confirmed=bool(r.confirmed),
                confirmed_by=r.confirmed_by,
                confirmed_at=r.confirmed_at,
            ))

        return summary, recent_items

    except Exception as exc:
        log.warning(f"[AI API] Could not build anomaly summary: {exc}")
        return AnomalySummary(
            total_detected=0, confirmed_fraud=0, false_positives=0,
            pending_review=0, avg_discrepancy_pct=0.0, severe_count=0,
        ), []


# ══════════════════════════════════════════════════════════════════════════════
# HELPERS — Notifications
# ══════════════════════════════════════════════════════════════════════════════

def _send_notification(recipient_id: str, message_type_str: str, message: str):
    try:
        from notification_service.engines.intake_handler import handle_intake
        from notification_service.models import NotificationRequest, MessageType, DeliveryChannel
        req = NotificationRequest(
            recipient_id=recipient_id,
            message_type=MessageType.GENERAL,
            message=message,
            channel=DeliveryChannel.IN_APP,
        )
        handle_intake(req)
    except Exception as exc:
        log.warning(f"[AI API] Notification to {recipient_id} failed: {exc}")


def _notify_fleet_manager_anomaly(result: dict):
    for fm_id in _get_fleet_manager_ids():
        _send_notification(
            fm_id,
            "GENERAL",
            f"Fuel anomaly detected on Trip {result['trip_id']}. "
            f"{result['explanation']} "
            f"Please review via POST /ai/anomaly/confirm.",
        )


def _notify_admin_managers_of_shortage(
    forecast: DemandForecastResponse,
    shortage_days: list[DailyForecast],
):
    """Notify every admin manager about predicted shortage in their ministry."""
    ministry_ids = _get_all_ministry_ids()
    dates_str    = ", ".join(str(d.date) for d in shortage_days[:3])
    suffix       = f" (and {len(shortage_days)-3} more)" if len(shortage_days) > 3 else ""
    for ministry_id in ministry_ids:
        for am_id in _get_admin_manager_ids_for_ministry(ministry_id):
            _send_notification(
                am_id,
                "GENERAL",
                f"AI Demand Forecast: {len(shortage_days)} shortage day(s) predicted "
                f"starting {dates_str}{suffix}. "
                f"Please review and accept/reject at GET /ai/dashboard/admin/{ministry_id}.",
            )


def _notify_fleet_manager_forecast_accepted(
    ministry_id: str, forecast_date: date, shortage_days: int, accepted_by: str
) -> bool:
    fm_ids = _get_fleet_manager_ids()
    for fm_id in fm_ids:
        _send_notification(
            fm_id,
            "GENERAL",
            f"Admin Manager ({accepted_by}) has ACCEPTED the demand forecast for {ministry_id}. "
            f"{shortage_days} shortage day(s) confirmed. "
            f"Please activate standby providers via POST /ai/shortage/activate-standby.",
        )
    return len(fm_ids) > 0


def _notify_standby_provider(provider: dict, shortage_date: date):
    provider_id = provider.get("provider_id") or provider.get("user_id")
    if not provider_id:
        return
    _send_notification(
        provider_id,
        "STANDBY_ASSIGNED",
        f"You have been activated as a standby provider for {shortage_date}. "
        f"Please confirm your availability and await further instructions.",
    )


def _notify_fleet_manager_activation(
    activated_by: str, activated: list[ActivatedProvider], dates: list[date]
):
    dates_str = ", ".join(str(d) for d in dates)
    _send_notification(
        activated_by,
        "GENERAL",
        f"Standby activation confirmed. {len(activated)} provider(s) activated "
        f"for shortage dates: {dates_str}. Providers have been notified.",
    )
