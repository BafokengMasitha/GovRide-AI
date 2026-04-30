"""
ai_demand_forecasting/engines/db_data_loader.py
-------------------------------------------------
Exports live PostgreSQL data to the CSV files that `feature_engineering.py`
reads from. This is the bridge between "the system is running and
accumulating real data" and "the retraining pipeline still loads CSVs".

Design reference (AI_MODULE_DESIGN §2.2 Continuous Learning Pipeline):
  "Scheduled batch jobs periodically extract this data, recalculate
   feature weights, and deploy updated model artifacts."

Usage:
    from ai_demand_forecasting.engines.db_data_loader import refresh_training_data
    refresh_training_data()          # overwrites CSVs with live DB snapshot
    run_pipeline(model="both")       # then retrain from the refreshed CSVs

Safety:
  - If the DB is empty or unreachable, the existing CSVs are left untouched
    — training falls back to seed data automatically.
  - Admin-confirmed anomaly labels (ai_predictions table) are merged into
    the training set as the semi-supervised feedback channel.
"""

import csv
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

log = logging.getLogger("govride.ai.db_loader")


def _seed_dir() -> Path:
    """Resolve the seed_data dir — same logic as feature_engineering._seed_dir."""
    here = Path(__file__).parent
    candidates = [
        here.parent.parent.parent / "seed_data",        # backend_new/seed_data
        here.parent.parent.parent.parent / "seed_data", # govride_backend/seed_data
        Path("/app/seed_data"),
    ]
    for p in candidates:
        if p.exists():
            return p
    # Default: create backend_new/seed_data if nothing exists yet
    target = here.parent.parent.parent / "seed_data"
    target.mkdir(parents=True, exist_ok=True)
    return target


# ---------------------------------------------------------------------------
# Trip requests → trip_requests.csv
# ---------------------------------------------------------------------------

def _export_trips(db) -> int:
    from database.schema import TripRecord
    rows = db.query(TripRecord).all()
    if not rows:
        return 0

    sd = _seed_dir()
    out = sd / "trip_requests.csv"
    fields = [
        "request_id", "user_id", "pickup_location", "destination", "trip_date",
        "purpose", "passengers", "status", "approved_by", "approved_at",
        "rejection_reason", "assigned_vehicle_id", "assigned_driver_id",
        "allocated_by", "allocated_at", "token_id", "priority_score",
        "terrain_difficulty_score", "vehicle_hint", "created_at", "started_at",
        "arrived_at", "completed_at", "gps_track", "current_latitude",
        "current_longitude", "pickup_district", "destination_district",
        "start_km", "end_km", "routine_trip_id",
    ]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for t in rows:
            w.writerow({
                "request_id":               t.trip_id,
                "user_id":                  t.user_id,
                "pickup_location":          t.pickup_location,
                "destination":              t.destination,
                "trip_date":                t.trip_date,
                "purpose":                  t.purpose,
                "passengers":               t.passengers,
                "status":                   t.status,
                "approved_by":              t.approved_by or "",
                "approved_at":              t.approved_at or "",
                "rejection_reason":         t.rejection_reason or "",
                "assigned_vehicle_id":      t.assigned_vehicle_id or "",
                "assigned_driver_id":       t.assigned_driver_id or "",
                "allocated_by":             t.allocated_by or "",
                "allocated_at":             t.allocated_at or "",
                "token_id":                 t.token_id or "",
                "priority_score":           t.priority_score or "",
                "terrain_difficulty_score": t.terrain_difficulty_score or "",
                "vehicle_hint":             t.vehicle_hint or "",
                "created_at":               t.created_at,
                "started_at":               t.started_at or "",
                "arrived_at":               t.arrived_at or "",
                "completed_at":             t.completed_at or "",
                "gps_track":                "",   # live GPS lives in ClickHouse
                "current_latitude":         "",
                "current_longitude":        "",
                "pickup_district":          "",
                "destination_district":     "",
                "start_km":                 "",
                "end_km":                   "",
                "routine_trip_id":          "",
            })
    log.info(f"[AI] Exported {len(rows)} trips → {out}")
    return len(rows)


# ---------------------------------------------------------------------------
# Billing records → billing_records.csv
# ---------------------------------------------------------------------------

def _export_billing(db) -> int:
    try:
        from database.schema import BillingRecord
    except ImportError:
        log.info("[AI] BillingRecord schema not found — skipping billing export")
        return 0

    rows = db.query(BillingRecord).all()
    if not rows:
        return 0

    sd = _seed_dir()
    out = sd / "billing_records.csv"
    fields = [
        "billing_id", "trip_id", "ministry_id", "employee_id", "vehicle_id",
        "vehicle_type", "driver_id", "is_private_provider", "pickup_district",
        "destination_district", "district_route", "start_km", "end_km",
        "distance_km", "distance_method", "rate_per_km", "trip_cost_lsl",
        "provider_payout_lsl", "category", "billed_at", "fiscal_year",
    ]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for b in rows:
            w.writerow({k: getattr(b, k, "") or "" for k in fields})
    log.info(f"[AI] Exported {len(rows)} billing records → {out}")
    return len(rows)


# ---------------------------------------------------------------------------
# Maintenance tasks → maintenance_tasks.csv
# ---------------------------------------------------------------------------

def _export_maintenance(db) -> int:
    try:
        from database.schema import MaintenanceTask
    except ImportError:
        return 0
    rows = db.query(MaintenanceTask).all()
    if not rows:
        return 0

    sd = _seed_dir()
    out = sd / "maintenance_tasks.csv"
    fields = ["task_id", "vehicle_id", "task_type", "status", "created_at", "due_at"]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for m in rows:
            w.writerow({k: getattr(m, k, "") or "" for k in fields})
    log.info(f"[AI] Exported {len(rows)} maintenance tasks → {out}")
    return len(rows)


# ---------------------------------------------------------------------------
# Admin anomaly confirmations → merged semi-supervised labels
# ---------------------------------------------------------------------------

def _export_anomaly_feedback(db) -> int:
    """
    Reads admin-confirmed anomaly labels from ai_predictions and writes them
    to anomaly_feedback.csv. The training pipeline can use this as an extra
    signal when recalibrating the Isolation Forest contamination parameter.
    """
    try:
        from database.schema import AIPrediction
    except ImportError:
        return 0

    rows = (
        db.query(AIPrediction)
          .filter(
              AIPrediction.prediction_type == "fuel_anomaly",
              AIPrediction.confirmed == True,   # noqa: E712
          )
          .all()
    )
    if not rows:
        return 0

    sd = _seed_dir()
    out = sd / "anomaly_feedback.csv"
    fields = ["trip_id", "label", "confirmed_by", "confirmed_at", "z_score", "severity"]
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for p in rows:
            w.writerow({
                "trip_id":       p.trip_id,
                "label":         p.confirmation_label or "",
                "confirmed_by":  p.confirmed_by or "",
                "confirmed_at":  p.confirmed_at or "",
                "z_score":       p.z_score or "",
                "severity":      p.anomaly_severity or "",
            })
    log.info(f"[AI] Exported {len(rows)} anomaly confirmations → {out}")
    return len(rows)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def refresh_training_data() -> dict:
    """
    Snapshot the live DB into seed CSVs so the training pipeline picks up
    current system data. Call this before run_pipeline() for retraining.

    Returns a dict with row counts per export. Empty counts mean the DB
    had nothing to export for that table — the existing CSV is preserved.
    """
    started_at = datetime.now()
    counts = {
        "trips": 0, "billing": 0, "maintenance": 0, "anomaly_feedback": 0,
    }

    try:
        from database.schema import SessionLocal
        db = SessionLocal()
    except Exception as exc:
        log.warning(f"[AI] DB unavailable, skipping refresh: {exc}")
        return {**counts, "status": "db_unavailable", "started_at": started_at.isoformat()}

    try:
        counts["trips"]            = _export_trips(db)
        counts["billing"]          = _export_billing(db)
        counts["maintenance"]      = _export_maintenance(db)
        counts["anomaly_feedback"] = _export_anomaly_feedback(db)
        status = "refreshed" if sum(counts.values()) > 0 else "no_data"
    except Exception as exc:
        log.error(f"[AI] refresh_training_data failed: {exc}", exc_info=True)
        status = "error"
    finally:
        db.close()

    elapsed = (datetime.now() - started_at).total_seconds()
    log.info(f"[AI] refresh_training_data complete in {elapsed:.1f}s: {counts}")
    return {**counts, "status": status, "started_at": started_at.isoformat(),
            "elapsed_seconds": round(elapsed, 1)}


if __name__ == "__main__":
    import json, logging as _logging
    _logging.basicConfig(level=_logging.INFO, format="%(asctime)s  %(levelname)-8s  %(message)s")
    print(json.dumps(refresh_training_data(), indent=2, default=str))
