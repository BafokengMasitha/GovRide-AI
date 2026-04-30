"""
database/crud.py
-----------------
CRUD (Create/Read/Update/Delete) operations for GovRide AI database.

Design reference: CQRS pattern — separate write (command) and read (query) operations.

These functions are used by:
  - API endpoints that persist data to PostgreSQL
  - Report service for querying completed trips
  - Billing service for ministry spend summaries
  - AI pipeline for training data extraction

All write operations go through the primary node.
All heavy read/reporting queries should use the replica session.
"""

from datetime import datetime
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, desc
from database.schema import (
    Ministry, MinistryBudget, User, Vehicle, Driver, TripRecord,
    TripToken, BillingRecord, MaintenanceTask, StandbyProvider,
    NotificationLog, AIPrediction, AuditLog, TripReportRecord
)


# ══════════════════════════════════════════════════════════════
# MINISTRY CRUD
# ══════════════════════════════════════════════════════════════

def get_ministry(db: Session, ministry_id: str) -> Optional[Ministry]:
    return db.query(Ministry).filter(Ministry.ministry_id == ministry_id).first()


def get_all_ministries(db: Session) -> list[Ministry]:
    return db.query(Ministry).filter(Ministry.is_active == True).all()


def get_ministry_spend(db: Session, ministry_id: str,
                        month_year: Optional[str] = None) -> dict:
    """Total spend for a ministry, optionally filtered by month."""
    q = db.query(func.sum(BillingRecord.trip_cost), func.count(BillingRecord.billing_id))\
          .filter(BillingRecord.ministry_id == ministry_id)
    if month_year:
        q = q.filter(BillingRecord.month_year == month_year)
    total_cost, trip_count = q.first()
    return {
        "ministry_id": ministry_id,
        "month_year":  month_year or "all-time",
        "total_spent_lsl": round(float(total_cost or 0), 2),
        "trip_count":  trip_count or 0,
    }


# ══════════════════════════════════════════════════════════════
# MINISTRY BUDGET CRUD
# ══════════════════════════════════════════════════════════════

def get_budget(db: Session, ministry_id: str,
               period_label: str) -> Optional[MinistryBudget]:
    return db.query(MinistryBudget).filter(
        MinistryBudget.ministry_id == ministry_id,
        MinistryBudget.period_label == period_label,
    ).first()


def get_all_budgets(db: Session, ministry_id: str) -> list[MinistryBudget]:
    return db.query(MinistryBudget)\
             .filter(MinistryBudget.ministry_id == ministry_id)\
             .order_by(desc(MinistryBudget.period_start))\
             .all()


def upsert_budget(db: Session, ministry_id: str, period_label: str,
                  period_start: datetime, period_end: datetime,
                  budget_lsl: float, created_by: Optional[str] = None,
                  notes: Optional[str] = None) -> MinistryBudget:
    """Insert or update a ministry budget period."""
    existing = get_budget(db, ministry_id, period_label)
    if existing:
        existing.budget_lsl  = budget_lsl
        existing.period_start = period_start
        existing.period_end   = period_end
        existing.notes        = notes
        db.commit()
        db.refresh(existing)
        return existing
    budget = MinistryBudget(
        ministry_id=ministry_id, period_label=period_label,
        period_start=period_start, period_end=period_end,
        budget_lsl=budget_lsl, spent_lsl=0.0,
        created_by=created_by, notes=notes,
    )
    db.add(budget)
    db.commit()
    db.refresh(budget)
    return budget


def update_budget_spent(db: Session, ministry_id: str,
                         month_year: str, amount: float) -> None:
    """Adds to spent_lsl for the matching budget period."""
    budgets = db.query(MinistryBudget)\
                .filter(MinistryBudget.ministry_id == ministry_id)\
                .all()
    for b in budgets:
        if b.period_start.strftime("%Y-%m") <= month_year <= b.period_end.strftime("%Y-%m"):
            b.spent_lsl = round((b.spent_lsl or 0) + amount, 2)
    db.commit()


def get_budget_summary(db: Session, ministry_id: str) -> dict:
    """Current budget utilisation for a ministry."""
    now = datetime.now()
    current = db.query(MinistryBudget).filter(
        MinistryBudget.ministry_id == ministry_id,
        MinistryBudget.period_start <= now,
        MinistryBudget.period_end >= now,
    ).order_by(desc(MinistryBudget.period_start)).first()

    all_budgets = get_all_budgets(db, ministry_id)
    total_spent = sum(b.spent_lsl or 0 for b in all_budgets)

    return {
        "ministry_id": ministry_id,
        "current_period": {
            "period_label":  current.period_label if current else None,
            "budget_lsl":    current.budget_lsl if current else 0,
            "spent_lsl":     current.spent_lsl if current else 0,
            "remaining_lsl": round((current.budget_lsl or 0) - (current.spent_lsl or 0), 2) if current else 0,
            "utilisation_pct": round((current.spent_lsl or 0) / max(1, current.budget_lsl or 1) * 100, 1) if current else 0,
        },
        "all_time_spent_lsl": round(total_spent, 2),
        "all_periods": [
            {
                "period_label": b.period_label,
                "budget_lsl":   b.budget_lsl,
                "spent_lsl":    b.spent_lsl or 0,
                "utilisation_pct": round((b.spent_lsl or 0) / max(1, b.budget_lsl) * 100, 1),
            }
            for b in all_budgets
        ],
    }


# ══════════════════════════════════════════════════════════════
# TRIP CRUD
# ══════════════════════════════════════════════════════════════

def create_trip(db: Session, **kwargs) -> TripRecord:
    trip = TripRecord(**kwargs)
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip


def get_trip_db(db: Session, trip_id: str) -> Optional[TripRecord]:
    return db.query(TripRecord).filter(TripRecord.trip_id == trip_id).first()


def get_trips_by_ministry(db: Session, ministry_id: str,
                            status: Optional[str] = None) -> list[TripRecord]:
    q = db.query(TripRecord).filter(TripRecord.ministry_id == ministry_id)
    if status:
        q = q.filter(TripRecord.status == status)
    return q.order_by(desc(TripRecord.created_at)).all()


def get_trips_by_user(db: Session, user_id: str) -> list[TripRecord]:
    return db.query(TripRecord)\
             .filter(TripRecord.user_id == user_id)\
             .order_by(desc(TripRecord.created_at))\
             .all()


def get_completed_trips(db: Session, ministry_id: Optional[str] = None,
                         month_year: Optional[str] = None) -> list[TripRecord]:
    """Used by billing service and AI pipeline."""
    q = db.query(TripRecord).filter(TripRecord.status == "completed")
    if ministry_id:
        q = q.filter(TripRecord.ministry_id == ministry_id)
    if month_year:
        q = q.filter(func.strftime("%Y-%m", TripRecord.completed_at) == month_year)
    return q.order_by(desc(TripRecord.completed_at)).all()


def update_trip_status(db: Session, trip_id: str, status: str,
                        **extra_fields) -> Optional[TripRecord]:
    trip = get_trip_db(db, trip_id)
    if not trip:
        return None
    trip.status     = status
    trip.updated_at = datetime.now()
    for k, v in extra_fields.items():
        setattr(trip, k, v)
    db.commit()
    db.refresh(trip)
    return trip


def mark_report_generated(db: Session, trip_id: str,
                            pdf_size: int, has_map: bool,
                            has_billing: bool, has_anomaly: bool) -> None:
    trip = get_trip_db(db, trip_id)
    if trip:
        trip.report_generated    = True
        trip.report_generated_at = datetime.now()
        db.commit()

    existing = db.query(TripReportRecord).filter(TripReportRecord.trip_id == trip_id).first()
    if existing:
        existing.generated_at      = datetime.now()
        existing.pdf_size_bytes    = pdf_size
        existing.has_map_snapshot  = has_map
        existing.has_billing       = has_billing
        existing.has_anomaly_flag  = has_anomaly
    else:
        rec = TripReportRecord(
            trip_id=trip_id, pdf_size_bytes=pdf_size,
            has_map_snapshot=has_map, has_billing=has_billing, has_anomaly_flag=has_anomaly,
        )
        db.add(rec)
    db.commit()


# ══════════════════════════════════════════════════════════════
# VEHICLE CRUD
# ══════════════════════════════════════════════════════════════

def get_vehicle(db: Session, vehicle_id: str) -> Optional[Vehicle]:
    return db.query(Vehicle).filter(Vehicle.vehicle_id == vehicle_id).first()


def get_available_vehicles(db: Session, vehicle_type: Optional[str] = None) -> list[Vehicle]:
    q = db.query(Vehicle).filter(Vehicle.current_status == "available")
    if vehicle_type:
        q = q.filter(Vehicle.vehicle_type == vehicle_type)
    return q.order_by(desc(Vehicle.readiness_score)).all()


def update_vehicle_status(db: Session, vehicle_id: str, status: str) -> None:
    v = get_vehicle(db, vehicle_id)
    if v:
        v.current_status = status
        v.updated_at = datetime.now()
        db.commit()


def update_vehicle_odometer(db: Session, vehicle_id: str, new_km: float) -> None:
    v = get_vehicle(db, vehicle_id)
    if v:
        v.odometer_km = new_km
        v.updated_at  = datetime.now()
        db.commit()


# ══════════════════════════════════════════════════════════════
# DRIVER CRUD
# ══════════════════════════════════════════════════════════════

def get_driver(db: Session, driver_id: str) -> Optional[Driver]:
    return db.query(Driver).filter(Driver.driver_id == driver_id).first()


def get_available_drivers(db: Session) -> list[Driver]:
    return db.query(Driver)\
             .filter(Driver.status == "available")\
             .order_by(Driver.hours_driven_this_period)\
             .all()


def update_driver_status(db: Session, driver_id: str, status: str) -> None:
    d = get_driver(db, driver_id)
    if d:
        d.status     = status
        d.updated_at = datetime.now()
        db.commit()


# ══════════════════════════════════════════════════════════════
# BILLING CRUD
# ══════════════════════════════════════════════════════════════

def create_billing_record(db: Session, **kwargs) -> BillingRecord:
    rec = BillingRecord(**kwargs)
    db.add(rec)
    db.commit()
    db.refresh(rec)
    # Update ministry budget spent
    if rec.ministry_id and rec.month_year:
        update_budget_spent(db, rec.ministry_id, rec.month_year, rec.trip_cost)
    return rec


def get_billing_by_ministry(db: Session, ministry_id: str,
                              month_year: Optional[str] = None) -> list[BillingRecord]:
    q = db.query(BillingRecord).filter(BillingRecord.ministry_id == ministry_id)
    if month_year:
        q = q.filter(BillingRecord.month_year == month_year)
    return q.order_by(desc(BillingRecord.billed_at)).all()


def get_ministry_spend_by_month(db: Session, ministry_id: str) -> list[dict]:
    """Monthly breakdown for chart display."""
    results = db.query(
        BillingRecord.month_year,
        func.sum(BillingRecord.trip_cost).label("total"),
        func.count(BillingRecord.billing_id).label("trips"),
        func.sum(BillingRecord.distance_km).label("distance"),
    ).filter(BillingRecord.ministry_id == ministry_id)\
     .group_by(BillingRecord.month_year)\
     .order_by(BillingRecord.month_year)\
     .all()
    return [
        {"month_year": r.month_year, "total_lsl": round(r.total or 0, 2),
         "trips": r.trips, "distance_km": round(r.distance or 0, 2)}
        for r in results
    ]


# ══════════════════════════════════════════════════════════════
# AI CRUD
# ══════════════════════════════════════════════════════════════

def create_ai_prediction(db: Session, **kwargs) -> AIPrediction:
    pred = AIPrediction(**kwargs)
    db.add(pred)
    db.commit()
    db.refresh(pred)
    return pred


def get_unconfirmed_anomalies(db: Session) -> list[AIPrediction]:
    return db.query(AIPrediction).filter(
        AIPrediction.prediction_type == "fuel_anomaly",
        AIPrediction.anomaly_detected == True,
        AIPrediction.confirmed == None,
    ).order_by(desc(AIPrediction.created_at)).all()


# ══════════════════════════════════════════════════════════════
# AUDIT LOG
# ══════════════════════════════════════════════════════════════

def write_audit(db: Session, actor_id: str, actor_role: str, action: str,
                entity_type: Optional[str] = None, entity_id: Optional[str] = None,
                old_value: Optional[dict] = None, new_value: Optional[dict] = None) -> None:
    entry = AuditLog(
        actor_id=actor_id, actor_role=actor_role, action=action,
        entity_type=entity_type, entity_id=entity_id,
        old_value=old_value, new_value=new_value,
    )
    db.add(entry)
    db.commit()


# ══════════════════════════════════════════════════════════════
# REPORTING QUERIES  (for Fleet Manager / Admin dashboards)
# ══════════════════════════════════════════════════════════════

def get_fleet_summary(db: Session) -> dict:
    """Aggregated fleet health snapshot."""
    total_v   = db.query(func.count(Vehicle.vehicle_id)).scalar() or 0
    avail_v   = db.query(func.count(Vehicle.vehicle_id)).filter(Vehicle.current_status=="available").scalar() or 0
    ontrip_v  = db.query(func.count(Vehicle.vehicle_id)).filter(Vehicle.current_status=="on_trip").scalar() or 0
    maint_v   = db.query(func.count(Vehicle.vehicle_id)).filter(Vehicle.current_status=="maintenance").scalar() or 0
    total_d   = db.query(func.count(Driver.driver_id)).scalar() or 0
    avail_d   = db.query(func.count(Driver.driver_id)).filter(Driver.status=="available").scalar() or 0
    total_t   = db.query(func.count(TripRecord.trip_id)).scalar() or 0
    pending_t = db.query(func.count(TripRecord.trip_id)).filter(TripRecord.status=="pending").scalar() or 0
    ongoing_t = db.query(func.count(TripRecord.trip_id)).filter(TripRecord.status.in_(["ongoing","arriving"])).scalar() or 0
    return {
        "vehicles": {"total":total_v,"available":avail_v,"on_trip":ontrip_v,"maintenance":maint_v},
        "drivers":  {"total":total_d,"available":avail_d},
        "trips":    {"total":total_t,"pending":pending_t,"active":ongoing_t},
    }
