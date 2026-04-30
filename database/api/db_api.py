"""
database/api/db_api.py
-----------------------
FastAPI router for database operations — budget management, DB stats, migration.
"""
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from sqlalchemy.orm import Session

from database.schema import get_db, create_all_tables, seed_default_data, MinistryBudget
from database.crud import (
    get_budget_summary, upsert_budget, get_all_budgets,
    get_ministry_spend_by_month, get_billing_by_ministry, get_fleet_summary,
    get_all_ministries, get_completed_trips,
)

router = APIRouter(prefix="/db", tags=["Database"])


class BudgetIn(BaseModel):
    ministry_id:   str
    period_label:  str           # e.g. "2025-Q1", "2025-06"
    period_start:  str           # ISO date string "2025-01-01"
    period_end:    str           # ISO date string "2025-03-31"
    budget_lsl:    float
    notes:         Optional[str] = None
    created_by:    Optional[str] = None


@router.post("/init", summary="Initialise database — create tables and seed default data")
def init_db(db: Session = Depends(get_db)):
    try:
        create_all_tables()
        seed_default_data(db)
        return {"success": True, "message": "Database initialised and seeded."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/status", summary="Database connection status and table counts")
def db_status(db: Session = Depends(get_db)):
    try:
        from database.schema import (Ministry, User, Vehicle, Driver,
                                      TripRecord, BillingRecord, MaintenanceTask)
        counts = {
            "ministries":   db.query(Ministry).count(),
            "users":        db.query(User).count(),
            "vehicles":     db.query(Vehicle).count(),
            "drivers":      db.query(Driver).count(),
            "trips":        db.query(TripRecord).count(),
            "billing":      db.query(BillingRecord).count(),
            "maintenance":  db.query(MaintenanceTask).count(),
        }
        import os
        db_url = os.getenv("DATABASE_URL", "sqlite:///./govride_dev.db")
        return {
            "success":     True,
            "connected":   True,
            "database_url": db_url.split("@")[-1] if "@" in db_url else db_url,
            "table_counts": counts,
            "engine_type": "postgresql" if "postgresql" in db_url else "sqlite (dev)",
        }
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Database connection failed: {e}")


@router.get("/fleet-summary", summary="Aggregated fleet stats from DB")
def db_fleet_summary(db: Session = Depends(get_db)):
    try:
        return {"success": True, **get_fleet_summary(db)}
    except Exception as e:
        raise HTTPException(status_code=503, detail=str(e))


# ── BUDGET ENDPOINTS ──────────────────────────────

@router.post("/budgets", summary="Set or update a ministry budget period")
def set_budget(data: BudgetIn, db: Session = Depends(get_db)):
    try:
        period_start = datetime.fromisoformat(data.period_start)
        period_end   = datetime.fromisoformat(data.period_end)
        budget = upsert_budget(
            db, data.ministry_id, data.period_label,
            period_start, period_end, data.budget_lsl,
            created_by=data.created_by, notes=data.notes,
        )
        return {
            "success":      True,
            "budget_id":    budget.budget_id,
            "ministry_id":  budget.ministry_id,
            "period_label": budget.period_label,
            "budget_lsl":   budget.budget_lsl,
            "message":      f"Budget set for {data.ministry_id} / {data.period_label}",
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/budgets/{ministry_id}", summary="Get all budget periods for a ministry")
def get_budgets(ministry_id: str, db: Session = Depends(get_db)):
    budgets = get_all_budgets(db, ministry_id)
    return {
        "success":    True,
        "ministry_id": ministry_id,
        "budgets": [
            {
                "budget_id":      b.budget_id,
                "period_label":   b.period_label,
                "period_start":   b.period_start,
                "period_end":     b.period_end,
                "budget_lsl":     b.budget_lsl,
                "spent_lsl":      b.spent_lsl or 0,
                "remaining_lsl":  round(b.budget_lsl - (b.spent_lsl or 0), 2),
                "utilisation_pct": round((b.spent_lsl or 0) / max(1, b.budget_lsl) * 100, 1),
                "notes":          b.notes,
            }
            for b in budgets
        ],
    }


@router.get("/budgets/{ministry_id}/summary", summary="Current budget utilisation summary")
def budget_summary(ministry_id: str, db: Session = Depends(get_db)):
    try:
        return {"success": True, **get_budget_summary(db, ministry_id)}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/budgets/{ministry_id}/monthly", summary="Monthly spend breakdown for charts")
def monthly_spend(ministry_id: str, db: Session = Depends(get_db)):
    try:
        data = get_ministry_spend_by_month(db, ministry_id)
        return {"success": True, "ministry_id": ministry_id, "monthly": data}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/trips/completed", summary="All completed trips — used by AI pipeline")
def completed_trips(ministry_id: Optional[str] = None,
                    month_year: Optional[str] = None,
                    db: Session = Depends(get_db)):
    try:
        trips = get_completed_trips(db, ministry_id, month_year)
        return {
            "success": True,
            "count":   len(trips),
            "trips": [
                {
                    "trip_id":     t.trip_id,
                    "ministry_id": t.ministry_id,
                    "user_id":     t.user_id,
                    "destination": t.destination,
                    "distance_km": t.distance_km,
                    "priority_score": t.priority_score,
                    "terrain_difficulty_score": t.terrain_difficulty_score,
                    "actual_fuel_litres": t.actual_fuel_litres,
                    "started_at":  t.started_at,
                    "completed_at": t.completed_at,
                }
                for t in trips
            ],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
