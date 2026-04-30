"""
main.py — GovRide AI Unified Backend Application
Run: cd backend && uvicorn main:app --reload --port 8000
Dashboard: http://localhost:8000/app
API Docs:  http://localhost:8000/docs
"""
import sys, os
_base = os.path.dirname(__file__)
sys.path.insert(0, _base)
sys.path.insert(0, os.path.join(_base, 'services'))
sys.path.insert(0, os.path.join(_base, 'auth'))

from dotenv import load_dotenv
load_dotenv()   # reads .env → sets DATABASE_URL before schema.py is imported

# ── Create DB tables immediately so pool loaders find existing (empty) tables
# ── during module import — before the lifespan seeds them.
from database.schema import create_all_tables as _create_all_tables
_create_all_tables()

import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from datetime import datetime as _datetime

# ---------------------------------------------------------------------------
# Shared sort-key helper — fixes offset-naive vs offset-aware datetime crash.
# Used by every endpoint that sorts trips by created_at.
# ---------------------------------------------------------------------------
def _sort_dt(dt):
    if dt is None:
        return _datetime.min
    return dt.replace(tzinfo=None) if dt.tzinfo else dt


# ===========================================================================
# BACKGROUND TASK — Standby request expiry checker
# ===========================================================================

async def _check_standby_expirations():
    from datetime import datetime
    import logging
    log = logging.getLogger("standby_expiry")

    while True:
        await asyncio.sleep(60)
        try:
            from fleet_management.engines.standby_market_engine import (
                STANDBY_REQUESTS, STANDBY_PROVIDERS, get_provider_by_id
            )
            from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
            from fleet_management.models import TripStatus
            # Import notify at the top of the try block so it is always bound
            # before the inner try that uses it — fixes Pylance possibly-unbound warning
            from fleet_management.engines.notification_helper import notify

            now = datetime.now()
            for req_id, req in list(STANDBY_REQUESTS.items()):
                if req["status"] != "pending":
                    continue
                expires_at = req.get("expires_at")
                if not expires_at:
                    continue
                try:
                    exp_dt = datetime.fromisoformat(expires_at)
                except Exception:
                    continue

                if now < exp_dt:
                    continue

                req["status"]     = "expired"
                req["expired_at"] = now.isoformat()

                provider = get_provider_by_id(req["provider_id"])
                if provider:
                    provider.pending_request_id = None

                trip_id = req["trip_id"]
                trip = next((t for t in TRIP_REQUESTS if t.request_id == trip_id), None)

                log.warning(
                    f"[StandbyExpiry] Request {req_id} expired — "
                    f"provider {req['provider_id']} did not respond in time."
                )

                try:
                    notify(
                        recipient_id="F001",
                        message_type="general",
                        message=(
                            f"Standby provider {req['provider_id']} did not respond "
                            f"within 10 minutes for trip {trip_id}. "
                            f"Trying next available provider."
                        ),
                        trip_id=trip_id,
                    )
                    notify(
                        recipient_id=req["provider_id"],
                        message_type="general",
                        message=(
                            f"Your 10-minute response window for trip {trip_id} has expired. "
                            f"The request has been sent to another provider."
                        ),
                        trip_id=trip_id,
                    )
                except Exception:
                    pass

                if trip and trip.status == TripStatus.APPROVED:
                    try:
                        from fleet_management.engines.standby_market_engine import escalate_to_standby
                        pickup_lat = trip.current_latitude  or -29.3167
                        pickup_lon = trip.current_longitude or 27.4833
                        result = escalate_to_standby(trip_id, pickup_lat, pickup_lon)
                        if result.get("success"):
                            log.info(
                                f"[StandbyExpiry] Trip {trip_id} reassigned to "
                                f"{result['provider']['name']}."
                            )
                        else:
                            log.warning(
                                f"[StandbyExpiry] No more providers available for {trip_id}."
                            )
                            try:
                                notify(
                                    recipient_id="F001",
                                    message_type="general",
                                    message=(
                                        f"No standby providers available for trip {trip_id} "
                                        f"to {trip.destination}. Manual intervention required."
                                    ),
                                    trip_id=trip_id,
                                )
                            except Exception:
                                pass
                    except Exception as e:
                        log.error(f"[StandbyExpiry] Escalation failed for {trip_id}: {e}")

        except Exception as e:
            logging.getLogger("standby_expiry").error(f"[StandbyExpiry] Checker error: {e}")


def _reset_pool_caches():
    """
    Resets all fleet-engine in-memory cache flags so pools reload from DB
    on the next access (called after seeding completes).
    """
    try:
        import fleet_management.engines.trip_request_processor as _trp
        _trp._EMPLOYEES_LOADED = False
        _trp._EMPLOYEE_CACHE.clear()
        _trp._TRIPS_INITIALIZED = False
    except Exception:
        pass
    try:
        import fleet_management.engines.heuristic_allocation_engine as _hae
        _hae._CACHE_LOADED   = False;  _hae._ADMIN_MANAGERS_CACHE.clear()
        _hae._POOLS_LOADED   = False;  _hae._VEHICLE_POOL_CACHE.clear(); _hae._DRIVER_POOL_CACHE.clear()
        _hae._FM_CACHE_LOADED = False; _hae._FLEET_MANAGERS_CACHE.clear()
    except Exception:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialise the database and start background tasks on app startup."""
    import logging
    from database.schema import get_db, seed_default_data as _seed

    log = logging.getLogger("govride.startup")
    try:
        log.info("[GovRide DB] Tables already created at import time.")

        db = next(get_db())  # type: ignore[arg-type]
        try:
            _seed(db)
        finally:
            db.close()

        # Seed demo users (idempotent — skips existing)
        from database.seed_demo_users import seed_demo_users as _seed_demo
        db2 = next(get_db())  # type: ignore[arg-type]
        try:
            result = _seed_demo(db2)
            log.info(f"[GovRide DB] Demo users: {result}")
        finally:
            db2.close()

        # Seeding complete — reset pool caches so first real request reloads from DB
        _reset_pool_caches()
        log.info("[GovRide DB] Pool caches reset — will reload on first access.")

    except Exception as exc:
        log.error(f"[GovRide DB] Startup DB init failed: {exc}")
        raise

    task = asyncio.create_task(_check_standby_expirations())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(
    title="GovRide AI — Government Fleet Management Platform",
    lifespan=lifespan,
    description="Autonomous government fleet management system for Lesotho. 7 microservices, 70+ endpoints.",
    version="2.2.0",
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

# ── Routers ──────────────────────────────────────────────────
from fleet_management.api.fleet_management_api import router as fleet_router
from gis_service.api.gis_api                   import router as gis_router
from notification_service.api.notification_api import router as notif_router
from auth.auth_api                              import router as auth_router
from billing_service.api.billing_api           import router as billing_router
from ai_demand_forecasting.api.ai_api           import router as ai_router
from maintenance_service.api.maintenance_api   import router as maint_router
from report_service.api.report_api             import router as report_router
from hr_service.api.hr_api                     import router as hr_router
from database.api.db_api                       import router as db_router

app.include_router(auth_router)
app.include_router(fleet_router)
app.include_router(gis_router)
app.include_router(notif_router)
app.include_router(ai_router)
app.include_router(billing_router)
app.include_router(maint_router)
app.include_router(report_router)
app.include_router(hr_router)
app.include_router(db_router)

# ── Static dashboard (served at /app) ────────────────────────
_static = os.path.join(_base, 'static')
if os.path.exists(_static):
    app.mount("/app", StaticFiles(directory=_static, html=True), name="static")
    app.mount("/static", StaticFiles(directory=_static), name="static_files")

@app.get("/dashboard", include_in_schema=False)
def dashboard_redirect():
    return RedirectResponse(url="/app")

@app.get("/", tags=["Health"])
def root():
    return {
        "service": "GovRide AI", "version": "2.2.0", "status": "running",
        "dashboard": "/app", "docs": "/docs",
    }

@app.get("/health", tags=["Health"])
def health():
    return {"status": "healthy", "version": "2.2.0"}


# ══════════════════════════════════════════════════════════════
# DASHBOARD AGGREGATION ENDPOINTS
# ══════════════════════════════════════════════════════════════

@app.get("/api/dashboard/stats", tags=["Dashboard"])
def dashboard_stats():
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    from fleet_management.models import TripStatus, VehicleStatus, DriverStatus
    from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL, DRIVER_POOL
    v = VehicleStatus
    d = DriverStatus
    return {
        "trips": {s.value: sum(1 for tr in TRIP_REQUESTS if tr.status == s) for s in TripStatus},
        "fleet": {
            "total_vehicles":    len(VEHICLE_POOL),
            "available":         sum(1 for vv in VEHICLE_POOL if vv.current_status == v.AVAILABLE),
            "on_trip":           sum(1 for vv in VEHICLE_POOL if vv.current_status == v.ON_TRIP),
            "maintenance":       sum(1 for vv in VEHICLE_POOL if vv.current_status == v.MAINTENANCE),
            "total_drivers":     len(DRIVER_POOL),
            "drivers_available": sum(1 for dd in DRIVER_POOL if dd.status == d.AVAILABLE),
            "drivers_on_trip":   sum(1 for dd in DRIVER_POOL if dd.status == d.ON_TRIP),
            "drivers_suspended": sum(1 for dd in DRIVER_POOL if dd.status == d.SUSPENDED),
            "drivers_off_duty":  sum(1 for dd in DRIVER_POOL if dd.status == d.OFF_DUTY),
        },
        "billing":   {"total_records": 0, "total_billed_lsl": 0.0},
        "ai_alerts": {"unconfirmed_anomalies": 0},
        "notifications_sent": 0,
    }


@app.get("/api/dashboard/live-trips", tags=["Dashboard"])
def live_trips():
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    from fleet_management.models import TripStatus
    ongoing = [t for t in TRIP_REQUESTS if t.status in [TripStatus.ONGOING, TripStatus.ARRIVING]]
    return {"live_trips": [{
        "trip_id":              t.request_id,
        "status":               t.status,
        "destination":          t.destination,
        "pickup_location":      t.pickup_location,
        "destination_district": getattr(t, 'destination_district', 'Maseru'),
        "current_latitude":     t.current_latitude,
        "current_longitude":    t.current_longitude,
        "assigned_vehicle_id":  t.assigned_vehicle_id,
        "assigned_driver_id":   t.assigned_driver_id,
        "started_at":           t.started_at,
    } for t in ongoing], "count": len(ongoing)}


@app.get("/api/trips/all", tags=["Dashboard"])
def all_trips():
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    from database.db_loaders import load_trip_requests

    memory_trips = list(TRIP_REQUESTS)
    try:
        db_trips = load_trip_requests(active_only=False)
    except Exception:
        db_trips = []

    all_trips_dict = {}
    for t in memory_trips:
        all_trips_dict[t.request_id] = t
    for t in db_trips:
        if t.request_id not in all_trips_dict:
            all_trips_dict[t.request_id] = t

    trips = list(all_trips_dict.values())
    trips.sort(key=lambda t: _sort_dt(t.created_at), reverse=True)  # FIX: safe sort

    return {"trips": [{
        "trip_id":                  t.request_id,
        "user_id":                  t.user_id,
        "status":                   t.status,
        "pickup_location":          t.pickup_location,
        "destination":              t.destination,
        "trip_date":                t.trip_date,
        "purpose":                  t.purpose,
        "passengers":               t.passengers,
        "priority_score":           t.priority_score,
        "assigned_vehicle_id":      t.assigned_vehicle_id,
        "assigned_driver_id":       t.assigned_driver_id,
        "terrain_difficulty_score": t.terrain_difficulty_score,
        "vehicle_hint":             t.vehicle_hint,
        "created_at":               t.created_at,
        "started_at":               t.started_at,
        "completed_at":             t.completed_at,
        "approved_by":              t.approved_by,
        "rejection_reason":         t.rejection_reason,
    } for t in trips], "total": len(trips)}


def _build_name_resolver():
    """
    Returns (user_name_for, driver_name_for) — two callables that turn a
    user_id / driver_id into a human-readable name.
    """
    from fleet_management.engines.heuristic_allocation_engine import (
        DRIVER_POOL, ADMIN_MANAGERS, FLEET_MANAGERS,
    )
    from fleet_management.engines.trip_request_processor import EMPLOYEES

    user_names: dict = {}
    for u in list(EMPLOYEES) + list(ADMIN_MANAGERS) + list(FLEET_MANAGERS):
        user_names[u.user_id] = u.name
    driver_names: dict = {d.driver_id: d.name for d in DRIVER_POOL}

    def user_name_for(uid):
        if not uid:
            return None
        if uid in user_names:
            return user_names[uid]
        try:
            from database.schema import SessionLocal, User as DbUser
            db = SessionLocal()
            try:
                u = db.query(DbUser.name).filter(DbUser.user_id == uid).first()
                if u:
                    user_names[uid] = u.name
                    return u.name
            finally:
                db.close()
        except Exception:
            pass
        return uid

    def driver_name_for(did):
        if not did:
            return None
        return driver_names.get(did, did)

    return user_name_for, driver_name_for


@app.get("/api/trips/all-detailed", tags=["Dashboard"])
def all_trips_detailed():
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    from database.db_loaders import load_trip_requests
    user_name_for, driver_name_for = _build_name_resolver()

    memory_trips = list(TRIP_REQUESTS)
    try:
        db_trips = load_trip_requests(active_only=False)
    except Exception:
        db_trips = []

    all_trips_dict = {}
    for t in memory_trips:
        all_trips_dict[t.request_id] = t
    for t in db_trips:
        if t.request_id not in all_trips_dict:
            all_trips_dict[t.request_id] = t

    trips = list(all_trips_dict.values())
    trips.sort(key=lambda t: _sort_dt(t.created_at), reverse=True)  # FIX: safe sort

    return {"trips": [{
        "trip_id":                  t.request_id,
        "user_id":                  t.user_id,
        "user_name":                user_name_for(t.user_id),
        "status":                   t.status,
        "pickup_location":          t.pickup_location,
        "destination":              t.destination,
        "pickup_district":          getattr(t, 'pickup_district', 'Maseru'),
        "destination_district":     getattr(t, 'destination_district', 'Maseru'),
        "trip_date":                t.trip_date,
        "purpose":                  t.purpose,
        "passengers":               t.passengers,
        "priority_score":           t.priority_score,
        "assigned_vehicle_id":      t.assigned_vehicle_id,
        "assigned_driver_id":       t.assigned_driver_id,
        "assigned_driver_name":     driver_name_for(t.assigned_driver_id),
        "terrain_difficulty_score": t.terrain_difficulty_score,
        "vehicle_hint":             t.vehicle_hint,
        "routine_trip_id":          getattr(t, 'routine_trip_id', None),
        "created_at":               t.created_at,
        "started_at":               t.started_at,
        "completed_at":             t.completed_at,
        "approved_by":              t.approved_by,
        "approved_by_name":         user_name_for(t.approved_by),
        "current_latitude":         t.current_latitude,
        "current_longitude":        t.current_longitude,
        "pickup_latitude":          getattr(t, "pickup_latitude", None),
        "pickup_longitude":         getattr(t, "pickup_longitude", None),
        "destination_latitude":     getattr(t, "destination_latitude", None),
        "destination_longitude":    getattr(t, "destination_longitude", None),
    } for t in trips], "total": len(trips)}


@app.get("/api/trips/mine/{user_id}", tags=["Dashboard"])
def my_trips(user_id: str):
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    from database.db_loaders import load_trip_requests
    user_name_for, driver_name_for = _build_name_resolver()

    memory_trips = [t for t in TRIP_REQUESTS if t.user_id == user_id]
    try:
        all_db_trips = load_trip_requests(active_only=False)
        db_trips = [t for t in all_db_trips if t.user_id == user_id]
    except Exception:
        db_trips = []

    all_trips_dict = {}
    for t in memory_trips:
        all_trips_dict[t.request_id] = t
    for t in db_trips:
        if t.request_id not in all_trips_dict:
            all_trips_dict[t.request_id] = t

    trips = list(all_trips_dict.values())
    trips.sort(key=lambda t: _sort_dt(t.created_at), reverse=True)  # FIX: safe sort

    # Build a vehicle lookup so the employee can see the number plate and type,
    # not just the raw vehicle_id. Built lazily per request — VEHICLE_POOL is
    # an in-memory list so this is O(n) but n ≤ 100 for the small seed set.
    def _vehicle_detail(vid):
        if not vid:
            return None, None
        try:
            from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL
            v = next((x for x in VEHICLE_POOL if x.vehicle_id == vid), None)
            if v:
                reg  = getattr(v, 'registration_number', vid)
                vtyp = getattr(v, 'vehicle_type', None)
                vtyp = vtyp.value if hasattr(vtyp, 'value') else str(vtyp) if vtyp else None
                return reg, vtyp
        except Exception:
            pass
        return vid, None

    return {"trips": [{
        "trip_id":                  t.request_id,
        "status":                   t.status,
        "destination":              t.destination,
        "destination_district":     getattr(t, 'destination_district', 'Maseru'),
        "trip_date":                t.trip_date,
        "purpose":                  t.purpose,
        "priority_score":           t.priority_score,
        "assigned_vehicle_id":      t.assigned_vehicle_id,
        "vehicle_registration":     _vehicle_detail(t.assigned_vehicle_id)[0],
        "vehicle_type":             _vehicle_detail(t.assigned_vehicle_id)[1],
        "assigned_driver_id":       t.assigned_driver_id,
        "assigned_driver_name":     driver_name_for(t.assigned_driver_id),
        "terrain_difficulty_score": t.terrain_difficulty_score,
        "vehicle_hint":             t.vehicle_hint,
        "token_id":                 t.token_id,
        "created_at":               t.created_at,
        "started_at":               t.started_at,
        "completed_at":             t.completed_at,
        "rejection_reason":         t.rejection_reason,
        "pickup_location":          t.pickup_location,
        "pickup_latitude":          getattr(t, "pickup_latitude", None),
        "pickup_longitude":         getattr(t, "pickup_longitude", None),
        "destination_latitude":     getattr(t, "destination_latitude", None),
        "destination_longitude":    getattr(t, "destination_longitude", None),
        "routine_trip_id":          getattr(t, 'routine_trip_id', None),
    } for t in trips], "total": len(trips)}


@app.get("/api/trips/ministry/{ministry_id}", tags=["Dashboard"])
def ministry_trips(ministry_id: str):
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS, EMPLOYEES
    from database.db_loaders import load_trip_requests
    user_name_for, driver_name_for = _build_name_resolver()

    # Build employee ID set from in-memory pool
    emp_ids = {e.user_id for e in EMPLOYEES if e.ministry_id == ministry_id}

    # If pool is empty, fall back to DB for employee IDs
    if not emp_ids:
        try:
            from database.schema import SessionLocal, User as DbUser
            db = SessionLocal()
            try:
                rows = db.query(DbUser.user_id).filter(
                    DbUser.ministry_id == ministry_id,
                    DbUser.is_active == True,
                ).all()
                emp_ids = {r.user_id for r in rows}
            finally:
                db.close()
        except Exception:
            pass

    # Get trips from memory pool
    memory_trips = [t for t in TRIP_REQUESTS if t.user_id in emp_ids]

    # Also load from DB to catch completed/historical trips not in memory
    try:
        all_db_trips = load_trip_requests(active_only=False)
        db_trips = [t for t in all_db_trips if t.user_id in emp_ids]
    except Exception:
        db_trips = []

    # Combine and deduplicate
    trips_dict = {}
    for t in memory_trips:
        trips_dict[t.request_id] = t
    for t in db_trips:
        if t.request_id not in trips_dict:
            trips_dict[t.request_id] = t

    trips = list(trips_dict.values())
    trips.sort(key=lambda t: _sort_dt(t.created_at), reverse=True)  # FIX: safe sort

    return {"ministry_id": ministry_id, "trips": [{
        "trip_id":              t.request_id,
        "user_id":              t.user_id,
        "user_name":            user_name_for(t.user_id),
        "status":               t.status,
        "destination":          t.destination,
        "destination_district": getattr(t, 'destination_district', 'Maseru'),
        "trip_date":            t.trip_date,
        "purpose":              t.purpose,
        "priority_score":       t.priority_score,
        "created_at":           t.created_at,
        "assigned_vehicle_id":  t.assigned_vehicle_id,
        "assigned_driver_id":   t.assigned_driver_id,
        "assigned_driver_name": driver_name_for(t.assigned_driver_id),
        "completed_at":         t.completed_at,
        "routine_trip_id":      getattr(t, 'routine_trip_id', None),
    } for t in trips], "total": len(trips)}


@app.get("/api/trips/driver/{driver_id}", tags=["Dashboard"])
def driver_trips(driver_id: str):
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    from fleet_management.models import TripStatus
    user_name_for, _ = _build_name_resolver()
    trips = [t for t in TRIP_REQUESTS if t.assigned_driver_id == driver_id]

    if not trips:
        try:
            from database.db_loaders import load_trip_requests
            all_db_trips = load_trip_requests(active_only=False)
            trips = [t for t in all_db_trips if t.assigned_driver_id == driver_id]
        except Exception:
            pass

    return {"driver_id": driver_id, "trips": [{
        "trip_id":              t.request_id,
        "user_id":              t.user_id,
        "user_name":            user_name_for(t.user_id),
        "status":               t.status,
        "destination":          t.destination,
        "destination_district": getattr(t, 'destination_district', 'Maseru'),
        "pickup_location":      t.pickup_location,
        "trip_date":            t.trip_date,
        "purpose":              getattr(t, "purpose", None),
        "passengers":           getattr(t, "passengers", 1),
        "token_id":             t.token_id,
        "started_at":           t.started_at,
        "completed_at":         t.completed_at,
        "current_latitude":     t.current_latitude,
        "current_longitude":    t.current_longitude,
        "pickup_latitude":      getattr(t, "pickup_latitude", None),
        "pickup_longitude":     getattr(t, "pickup_longitude", None),
        "destination_latitude": getattr(t, "destination_latitude", None),
        "destination_longitude":getattr(t, "destination_longitude", None),
        "assigned_vehicle_id":  t.assigned_vehicle_id,
    } for t in trips],
    "active": [t.request_id for t in trips
               if t.status in [TripStatus.ALLOCATED, TripStatus.ONGOING, TripStatus.ARRIVING]]}


@app.get("/api/vehicles/all", tags=["Dashboard"])
def all_vehicles():
    from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL
    return {"vehicles": [{
        "vehicle_id":               v.vehicle_id,
        "registration_number":      v.registration_number,
        "vehicle_type":             v.vehicle_type,
        "fuel_type":                v.fuel_type,
        "capacity":                 v.capacity,
        "current_status":           v.current_status,
        "readiness_score":          v.readiness_score,
        "odometer_km":              v.odometer_km,
        "last_service_odometer_km": v.last_service_odometer_km,
        "km_since_service":         v.odometer_km - v.last_service_odometer_km,
        "current_latitude":         v.current_latitude,
        "current_longitude":        v.current_longitude,
    } for v in VEHICLE_POOL], "total": len(VEHICLE_POOL)}


@app.get("/api/drivers/all", tags=["Dashboard"])
def all_drivers():
    from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL
    return {"drivers": [{
        "driver_id":                d.driver_id,
        "name":                     d.name,
        "license_number":           d.license_number,
        "status":                   d.status,
        "hours_driven_this_period": d.hours_driven_this_period,
        "hours_remaining":          max(0.0, 60.0 - d.hours_driven_this_period),
        "current_vehicle_id":       d.current_vehicle_id,
        "district":                 getattr(d, "district", None),
        "parking_lot_id":           getattr(d, "parking_lot_id", None),
        "location":                 getattr(d, "location", None),
    } for d in DRIVER_POOL], "total": len(DRIVER_POOL)}


@app.get("/api/drivers/by-district", tags=["Dashboard"])
def drivers_by_district():
    from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL
    buckets: dict = {}
    totals = {"available": 0, "on_trip": 0, "off_duty": 0, "suspended": 0}
    for d in DRIVER_POOL:
        district = getattr(d, "district", None) or "Unassigned"
        b = buckets.setdefault(district, {
            "available": 0, "on_trip": 0, "off_duty": 0, "suspended": 0,
            "drivers":   [],
        })
        status = d.status.value if hasattr(d.status, "value") else str(d.status)
        if status in b:
            b[status] += 1
            totals[status] += 1
        b["drivers"].append({
            "driver_id":                d.driver_id,
            "name":                     d.name,
            "status":                   status,
            "hours_driven_this_period": d.hours_driven_this_period,
            "current_vehicle_id":       d.current_vehicle_id,
            "parking_lot_id":           getattr(d, "parking_lot_id", None),
        })
    return {"districts": buckets, "totals": totals, "total_drivers": len(DRIVER_POOL)}


@app.get("/api/parking_lots", tags=["Dashboard"])
def all_parking_lots():
    from database.schema import SessionLocal, ParkingLot
    db = SessionLocal()
    try:
        lots = db.query(ParkingLot).filter(ParkingLot.status == "active").all()
        return {
            "parking_lots": [{
                "parking_lot_id":   p.parking_lot_id,
                "parking_lot_name": p.parking_lot_name,
                "district":         p.district,
                "capital":          p.capital,
                "capacity":         p.capacity,
                "terrain_profile":  p.terrain_profile,
                "latitude":         p.latitude,
                "longitude":        p.longitude,
            } for p in lots],
            "total": len(lots),
        }
    finally:
        db.close()


@app.get("/api/users/by-role", tags=["Dashboard"])
def users_by_role(role: str = None, ministry_id: str = None):
    from database.schema import SessionLocal, User
    db = SessionLocal()
    try:
        from database.schema import Ministry
        # FIX: guard against None rows in Ministry query
        m_names = {
            m.ministry_id: m.name
            for m in db.query(Ministry).all()
            if m is not None and m.ministry_id is not None
        }

        q = db.query(User).filter(User.is_active == True)
        if role:
            q = q.filter(User.role == role)
        if ministry_id:
            q = q.filter(User.ministry_id == ministry_id)
        users = q.order_by(User.name).all()
        return {
            "users": [{
                "user_id":        u.user_id,
                "name":           u.name,
                "email":          u.email,
                "role":           u.role,
                "position_title": getattr(u, "position_title", None),
                "ministry_id":    u.ministry_id,
                "ministry_name":  m_names.get(u.ministry_id),
                "office_district":getattr(u, "office_district", None),
            } for u in users if u is not None],
            "total": len(users),
        }
    finally:
        db.close()


@app.get("/api/ministries/all", tags=["Dashboard"])
def all_ministries():
    from database.schema import SessionLocal, Ministry
    db = SessionLocal()
    try:
        ministries = db.query(Ministry).filter(Ministry.is_active == True).all()
        return {"ministries": [
            {"ministry_id": m.ministry_id, "name": m.name, "tier": m.tier,
             "priority_multiplier": m.priority_multiplier, "annual_budget_lsl": m.annual_budget_lsl}
            for m in ministries
        ], "total": len(ministries)}
    finally:
        db.close()


@app.get("/api/districts", tags=["GIS"])
def get_districts():
    from gis_service.api.gis_api import get_all_districts
    return get_all_districts()


@app.post("/api/trips/estimate-distance", tags=["GIS"])
def estimate_distance(data: dict):
    from fleet_management.models import estimate_trip_distance
    return estimate_trip_distance(
        pickup_district      = data.get("pickup_district", "maseru"),
        destination_district = data.get("destination_district", "maseru"),
        gps_distance_km      = data.get("gps_distance_km"),
        odometer_distance_km = data.get("odometer_distance_km"),
        pickup_lat           = data.get("pickup_lat"),
        pickup_lon           = data.get("pickup_lon"),
        dest_lat             = data.get("dest_lat"),
        dest_lon             = data.get("dest_lon"),
    )


from pydantic import BaseModel as PBM
from typing import Optional as Opt

class BudgetSetIn(PBM):
    budget_lsl: float
    period: Opt[str] = "2025/26"
    notes: Opt[str] = None

@app.get("/api/budget/{ministry_id}", tags=["Budget"])
def get_budget(ministry_id: str):
    from billing_service.engines.billing_record_manager import get_ministry_summary, check_budget_warning
    summary = get_ministry_summary(ministry_id)
    warning = check_budget_warning(ministry_id)
    return {**summary, **warning}

@app.post("/api/budget/{ministry_id}", tags=["Budget"])
def set_budget(ministry_id: str, data: BudgetSetIn):
    from billing_service.models import BudgetSetRequest
    from billing_service.engines.billing_record_manager import set_ministry_budget
    req = BudgetSetRequest(
        fiscal_year      = data.period or "2025/26",
        total_budget_lsl = data.budget_lsl,
        notes            = data.notes,
        set_by           = "admin",
    )
    budget = set_ministry_budget(ministry_id, req)
    return {
        "success":     True,
        "ministry_id": ministry_id,
        "budget_lsl":  budget.total_budget_lsl,
        "period":      budget.fiscal_year,
        "message":     f"Budget of M{budget.total_budget_lsl:,.2f} set for {ministry_id} ({budget.fiscal_year})",
    }


@app.get("/api/routine-templates/{ministry_id}", tags=["Routine Trips"])
def get_ministry_templates(ministry_id: str):
    from fleet_management.engines.routine_trips_engine import get_all_templates
    templates = get_all_templates(ministry_id)
    return {"templates": templates, "total": len(templates), "ministry_id": ministry_id}


@app.get("/api/standby/provider/{provider_id}", tags=["Standby"])
def get_provider_dashboard(provider_id: str):
    from fleet_management.engines.standby_market_engine import (
        get_provider_by_id, get_all_requests_for_provider, get_provider_billing
    )
    p = get_provider_by_id(provider_id)
    if not p:
        from fastapi import HTTPException
        raise HTTPException(404, f"Provider '{provider_id}' not found.")
    return {
        "provider_id":       p.provider_id,
        "name":              p.name,
        "driver_name":       p.driver_name,
        "vehicle_type":      p.vehicle_type,
        "capacity":          p.capacity,
        "reliability_score": p.reliability_score,
        "is_available":      p.is_available,
        "current_trip_id":   p.current_trip_id,
        "requests":          get_all_requests_for_provider(provider_id),
        "billing":           get_provider_billing(provider_id),
    }

@app.get("/api/standby/provider/{provider_id}/requests", tags=["Standby"])
def get_provider_requests(provider_id: str):
    from fleet_management.engines.standby_market_engine import get_all_requests_for_provider
    return {"requests": get_all_requests_for_provider(provider_id)}

@app.post("/api/standby/requests/{request_id}/accept", tags=["Standby"])
def accept_request(request_id: str, provider_id: str):
    from fleet_management.engines.standby_market_engine import accept_standby_request
    result = accept_standby_request(request_id, provider_id)
    if not result["success"]:
        from fastapi import HTTPException
        raise HTTPException(400, result["errors"])
    return result

@app.post("/api/standby/requests/{request_id}/reject", tags=["Standby"])
def reject_request(request_id: str, provider_id: str, reason: str = ""):
    from fleet_management.engines.standby_market_engine import reject_standby_request
    result = reject_standby_request(request_id, provider_id, reason)
    if not result["success"]:
        from fastapi import HTTPException
        raise HTTPException(400, result["errors"])
    return result

@app.get("/api/standby/providers", tags=["Standby"])
def list_all_providers():
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS
    return {"providers": [
        {
            "provider_id":       p.provider_id,
            "name":              p.name,
            "driver_name":       p.driver_name,
            "vehicle_type":      p.vehicle_type,
            "is_available":      p.is_available,
            "current_trip_id":   p.current_trip_id,
            "reliability_score": p.reliability_score,
        }
        for p in STANDBY_PROVIDERS
    ]}


@app.post("/api/optimize/batch", tags=["Optimization"])
def batch_optimize(trip_date: Opt[str] = None, vehicle_type: Opt[str] = None):
    from fleet_management.engines.optimization_engine import batch_solve
    from datetime import datetime
    dt = datetime.strptime(trip_date, "%Y-%m-%d") if trip_date else datetime.now()
    return batch_solve(dt, vehicle_type_filter=vehicle_type)


@app.get("/api/director/pending-signatures", tags=["Director"])
def get_director_pending():
    from fleet_management.engines.priority_policy_engine import DIRECTOR_PENDING
    from fleet_management.engines.trip_request_processor import TRIP_REQUESTS
    items = []
    for trip_id, info in DIRECTOR_PENDING.items():
        trip = next((t for t in TRIP_REQUESTS if t.request_id == trip_id), None)
        if trip:
            items.append({
                "trip_id":              trip_id,
                "admin_id":             info["admin_id"],
                "director_id":          info["director_id"],
                "destination":          trip.destination,
                "destination_district": trip.destination_district,
                "user_id":              trip.user_id,
                "trip_date":            trip.trip_date,
                "status":               trip.status,
                "priority_score":       trip.priority_score,
            })
    return {"pending": items, "total": len(items)}


class DriverStatusIn(PBM):
    status: str
    reason: Opt[str] = None

@app.patch("/fleet/fleet/drivers/{driver_id}/status", tags=["Fleet Management"])
def update_driver_status(driver_id: str, data: DriverStatusIn):
    from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL
    from fleet_management.models import DriverStatus
    from fastapi import HTTPException
    driver = next((d for d in DRIVER_POOL if d.driver_id == driver_id), None)
    if not driver:
        raise HTTPException(status_code=404, detail=f"Driver '{driver_id}' not found.")
    try:
        driver.status = DriverStatus(data.status)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid status '{data.status}'.")
    return {
        "success":   True,
        "driver_id": driver_id,
        "name":      driver.name,
        "status":    driver.status.value,
        "reason":    data.reason,
    }


@app.get("/debug/elevation")
def debug_elevation(lat: float = -29.3431, lon: float = 27.5288):
    import httpx
    results = {}
    try:
        r = httpx.post(
            "https://api.open-elevation.com/api/v1/lookup",
            json={"locations": [{"latitude": lat, "longitude": lon}]},
            timeout=15,
        )
        results["open_elevation"] = {"status": r.status_code, "data": r.json()}
    except Exception as e:
        results["open_elevation"] = {"error": str(e)}
    try:
        query = f"[out:json];way(around:500,{lat},{lon})[highway];out tags 1;"
        r = httpx.post(
            "https://overpass-api.de/api/interpreter",
            data={"data": query},
            timeout=15,
        )
        results["overpass"] = {"status": r.status_code, "elements": len(r.json().get("elements", []))}
    except Exception as e:
        results["overpass"] = {"error": str(e)}
    return results


# ═══════════════════════════════════════════════════════════════════
# FUEL MANAGEMENT API  (injected 2026-04-29)
# All /api/fuel/* routes delegating to fuel_tracking_engine.py
# ═══════════════════════════════════════════════════════════════════

import os as _os

# ── Vehicle fuel profiles ────────────────────────────────────────

@app.get("/api/fuel/profile/{vehicle_id}", tags=["Fuel"])
def api_get_fuel_profile(vehicle_id: str):
    from fleet_management.engines.fuel_tracking_engine import get_vehicle_fuel_profile
    return get_vehicle_fuel_profile(vehicle_id)

@app.post("/api/fuel/profile/{vehicle_id}", tags=["Fuel"])
def api_set_fuel_profile(vehicle_id: str, data: dict):
    from fleet_management.engines.fuel_tracking_engine import set_vehicle_fuel_profile
    result = set_vehicle_fuel_profile(
        vehicle_id           = vehicle_id,
        km_per_litre         = float(data.get("km_per_litre", 0)),
        tank_capacity_litres = float(data.get("tank_capacity_litres", 0)),
        set_by               = data.get("set_by", "fleet_manager"),
    )
    if not result.get("success"):
        raise HTTPException(400, result.get("errors", ["Failed"]))
    return result

# ── Fuel prices ──────────────────────────────────────────────────

@app.get("/api/fuel/prices", tags=["Fuel"])
def api_get_fuel_prices():
    from fleet_management.engines.fuel_tracking_engine import get_fuel_prices
    return get_fuel_prices()

@app.post("/api/fuel/prices", tags=["Fuel"])
def api_update_fuel_price(data: dict):
    from fleet_management.engines.fuel_tracking_engine import update_fuel_price
    result = update_fuel_price(
        fuel_type       = data.get("fuel_type", "petrol"),
        price_per_litre = float(data.get("price_per_litre", 0)),
        effective_date  = data.get("effective_date", ""),
        set_by          = data.get("set_by", "fleet_manager"),
    )
    if not result.get("success"):
        raise HTTPException(400, result.get("errors", ["Failed"]))
    return result

# ── Refills ──────────────────────────────────────────────────────

@app.post("/api/fuel/refills", tags=["Fuel"])
def api_initiate_refill(data: dict):
    from fleet_management.engines.fuel_tracking_engine import initiate_refill
    result = initiate_refill(
        vehicle_id       = data.get("vehicle_id", ""),
        driver_id        = data.get("driver_id", ""),
        fuel_type        = data.get("fuel_type", "petrol"),
        filling_station  = data.get("filling_station", ""),
        gauge_before     = data.get("gauge_before", "empty"),
        litres_filled    = float(data.get("litres_filled", 0)),
        odometer_at_fill = float(data.get("odometer_at_fill", 0)),
    )
    if not result.get("success"):
        raise HTTPException(400, result.get("errors", ["Failed"]))
    return result

@app.get("/api/fuel/refills", tags=["Fuel"])
def api_get_all_refills():
    from fleet_management.engines.fuel_tracking_engine import get_all_refills
    return get_all_refills()

@app.get("/api/fuel/refills/driver/{driver_id}", tags=["Fuel"])
def api_get_driver_refills(driver_id: str):
    from fleet_management.engines.fuel_tracking_engine import get_driver_refill_history
    return get_driver_refill_history(driver_id)

@app.get("/api/fuel/refills/vehicle/{vehicle_id}", tags=["Fuel"])
def api_get_vehicle_refills(vehicle_id: str):
    from fleet_management.engines.fuel_tracking_engine import get_vehicle_refill_history
    return get_vehicle_refill_history(vehicle_id)

@app.get("/api/fuel/refills/{refill_id}", tags=["Fuel"])
def api_get_refill(refill_id: str):
    from fleet_management.engines.fuel_tracking_engine import get_refill
    result = get_refill(refill_id)
    if not result.get("success"):
        raise HTTPException(404, f"Refill {refill_id} not found")
    return result

@app.post("/api/fuel/refills/{refill_id}/receipt", tags=["Fuel"])
async def api_upload_receipt(refill_id: str, file: UploadFile = File(...)):
    """Driver uploads PDF receipt — confirms the pending refill."""
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files accepted")
    upload_dir = _os.path.join(_os.path.dirname(__file__), "static", "receipts")
    _os.makedirs(upload_dir, exist_ok=True)
    filename = f"{refill_id}_{file.filename}"
    filepath = _os.path.join(upload_dir, filename)
    with open(filepath, "wb") as f:
        f.write(await file.read())
    from fleet_management.engines.fuel_tracking_engine import confirm_refill_with_receipt
    result = confirm_refill_with_receipt(
        refill_id    = refill_id,
        receipt_path = f"/static/receipts/{filename}",
    )
    if not result.get("success"):
        raise HTTPException(400, result.get("errors", ["Failed"]))
    return result

# ── Anomalies ────────────────────────────────────────────────────

@app.get("/api/fuel/anomalies", tags=["Fuel"])
def api_get_fuel_anomalies(status: str = None):
    from fleet_management.engines.fuel_tracking_engine import get_fuel_anomalies
    return get_fuel_anomalies(status)

@app.post("/api/fuel/anomalies/{anomaly_id}/review", tags=["Fuel"])
def api_review_fuel_anomaly(anomaly_id: str, data: dict):
    from fleet_management.engines.fuel_tracking_engine import review_anomaly
    result = review_anomaly(
        anomaly_id  = anomaly_id,
        reviewer_id = data.get("reviewer_id", "fleet_manager"),
        action      = data.get("action", "dismissed"),
        notes       = data.get("notes", ""),
    )
    if not result.get("success"):
        raise HTTPException(400, result.get("errors", ["Failed"]))
    return result
