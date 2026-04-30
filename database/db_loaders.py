"""
database/db_loaders.py
-----------------------
Bridges the PostgreSQL database and the fleet management service's
Pydantic model layer.

Provides:
  - load_vehicle_pool()  → list[fm.Vehicle]
  - load_driver_pool()   → list[fm.Driver]
  - load_user_pool()     → list[fm.User]  (filtered by role)
  - load_trip_requests() → list[fm.TripRequest]  (non-completed trips)

  - sync_vehicle_status(vehicle_id, status)
  - sync_vehicle_odometer(vehicle_id, odometer_km, last_service_km, readiness_score)
  - sync_vehicle_service(vehicle_id, last_service_date, last_service_odometer_km)
  - sync_driver_status(driver_id, status, current_vehicle_id)
  - sync_driver_hours(driver_id, hours, period_start)
  - persist_trip(trip)          — upsert a TripRequest into the DB
  - persist_token(token)        — upsert a TripToken into the DB
  - persist_maintenance_task(task)   — upsert a maintenance task into the DB
  - persist_maintenance_record(rec)  — insert a maintenance record into the DB

Design:
  The fleet management engines work exclusively with Pydantic models (no
  SQLAlchemy coupling). This module handles all DB I/O so the engines remain
  stateless and testable.

  State changes (vehicle status, driver hours, etc.) are written to the DB
  immediately via sync_* functions called from within the engine functions.
"""

import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

# SQLAlchemy models
from database.schema import (
    SessionLocal,
    Vehicle   as DbVehicle,
    Driver    as DbDriver,
    User      as DbUser,
    TripRecord as DbTrip,
    TripToken  as DbToken,
    MaintenanceTask   as DbMaintenanceTask,
    MaintenanceRecord as DbMaintenanceRecord,
)

# Fleet management Pydantic models
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'services'))

from fleet_management.models import (
    Vehicle        as FmVehicle,
    VehicleType,
    VehicleStatus,
    FuelType,
    Driver         as FmDriver,
    DriverStatus,
    User           as FmUser,
    UserRole,
    EmployeeCategory,
    TripRequest    as FmTrip,
    TripStatus,
    TripToken      as FmToken,
    TokenMode,
)
from maintenance_service.models import (
    MaintenanceTask   as FmMaintenanceTask,
    MaintenanceRecord as FmMaintenanceRecord,
    TaskStatus,
    TaskType,
)

log = logging.getLogger("govride.db_loaders")


# ── helpers ───────────────────────────────────────────────────────────────────

def _db() -> Session:
    return SessionLocal()


def _safe_vehicle_type(val: str) -> VehicleType:
    mapping = {
        "sedan": VehicleType.SEDAN, "suv": VehicleType.SUV,
        "4x4": VehicleType.FOUR_BY_FOUR, "minibus": VehicleType.MINIBUS,
        "truck": VehicleType.TRUCK,
    }
    return mapping.get(str(val).lower(), VehicleType.SEDAN)


def _safe_fuel_type(val: str) -> FuelType:
    mapping = {
        "petrol": FuelType.PETROL, "diesel": FuelType.DIESEL,
        "hybrid": FuelType.HYBRID, "electric": FuelType.ELECTRIC,
    }
    return mapping.get(str(val).lower(), FuelType.PETROL)


def _safe_vehicle_status(val: str) -> VehicleStatus:
    mapping = {
        "available": VehicleStatus.AVAILABLE,
        "on_trip":   VehicleStatus.ON_TRIP,
        "maintenance": VehicleStatus.MAINTENANCE,
    }
    return mapping.get(str(val).lower(), VehicleStatus.AVAILABLE)


def _safe_driver_status(val: str) -> DriverStatus:
    mapping = {
        "available":  DriverStatus.AVAILABLE,
        "on_trip":    DriverStatus.ON_TRIP,
        "off_duty":   DriverStatus.OFF_DUTY,
        "suspended":  DriverStatus.SUSPENDED,
    }
    return mapping.get(str(val).lower(), DriverStatus.AVAILABLE)


def _safe_user_role(val: str) -> UserRole:
    mapping = {
        "employee":      UserRole.EMPLOYEE,
        "admin_manager": UserRole.ADMIN_MANAGER,
        "fleet_manager": UserRole.FLEET_MANAGER,
        "driver":        UserRole.DRIVER,
        "hr_employee":   UserRole.HR_EMPLOYEE,
    }
    return mapping.get(str(val).lower(), UserRole.EMPLOYEE)


def _safe_trip_status(val: str) -> TripStatus:
    mapping = {s.value: s for s in TripStatus}
    return mapping.get(str(val).lower(), TripStatus.PENDING)


def _safe_token_mode(val: str) -> TokenMode:
    return TokenMode.QR if str(val).lower() == "qr" else TokenMode.TEXT


# ── Vehicle conversions ───────────────────────────────────────────────────────

def _db_vehicle_to_fm(v: DbVehicle) -> FmVehicle:
    return FmVehicle(
        vehicle_id=v.vehicle_id,
        registration_number=v.registration_number,
        vehicle_type=_safe_vehicle_type(v.vehicle_type),
        fuel_type=_safe_fuel_type(v.fuel_type),
        capacity=v.capacity,
        current_status=_safe_vehicle_status(v.current_status),
        readiness_score=float(v.readiness_score or 1.0),
        odometer_km=float(v.odometer_km or 0.0),
        last_service_odometer_km=float(v.last_service_odometer_km or 0.0),
        manufacture_date=v.manufacture_date,
        last_service_date=v.last_service_date,
        location=v.location,
        # New 2026-04-26 small-seed-set fields
        district=getattr(v, "district", None),
        parking_lot_id=getattr(v, "parking_lot_id", None),
        current_latitude=getattr(v, "current_latitude", None),
        current_longitude=getattr(v, "current_longitude", None),
    )


# ── Driver conversions ────────────────────────────────────────────────────────

def _db_driver_to_fm(d: DbDriver) -> FmDriver:
    return FmDriver(
        driver_id=d.driver_id,
        name=d.name,
        license_number=d.license_number,
        status=_safe_driver_status(d.status),
        hours_driven_this_period=float(d.hours_driven_this_period or 0.0),
        hours_period_start=d.hours_period_start or datetime.now(),
        current_vehicle_id=d.current_vehicle_id,
        # Small-seed-set fields — surfaced to the fleet-manager dashboard
        district=getattr(d, "district", None),
        parking_lot_id=getattr(d, "parking_lot_id", None),
        location=getattr(d, "home_location", None),
    )


# ── User conversions ──────────────────────────────────────────────────────────

def _db_user_to_fm(u: DbUser) -> FmUser:
    cat = None
    if u.priority_tier in ("A", "B", "C"):
        cat = EmployeeCategory(u.priority_tier)
    return FmUser(
        user_id=u.user_id,
        name=u.name,
        email=u.email,
        role=_safe_user_role(u.role),
        ministry_id=u.ministry_id,
        category=cat,
        is_active=bool(u.is_active),
    )


# ── Trip conversions ──────────────────────────────────────────────────────────

def _db_trip_to_fm(t: DbTrip) -> FmTrip:
    return FmTrip(
        request_id=t.trip_id,
        user_id=t.user_id,
        pickup_location=t.pickup_location,
        destination=t.destination,
        trip_date=t.trip_date,
        purpose=t.purpose,
        passengers=t.passengers or 1,
        status=_safe_trip_status(t.status),
        approved_by=t.approved_by,
        approved_at=t.approved_at,
        rejection_reason=t.rejection_reason,
        assigned_vehicle_id=t.assigned_vehicle_id,
        assigned_driver_id=t.assigned_driver_id,
        allocated_by=t.allocated_by,
        allocated_at=t.allocated_at,
        token_id=t.token_id,
        priority_score=t.priority_score,
        terrain_difficulty_score=t.terrain_difficulty_score,
        vehicle_hint=t.vehicle_hint,
        started_at=t.started_at,
        arrived_at=t.arrived_at,
        completed_at=t.completed_at,
    )


def _db_token_to_fm(t: DbToken) -> FmToken:
    return FmToken(
        token_id=t.token_id,
        trip_id=t.trip_id,
        token_value=t.token_value,
        mode=_safe_token_mode(t.mode),
        issued_at=t.issued_at,
        expires_at=t.expires_at,
        is_used=bool(t.is_used),
    )


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC LOADERS
# ══════════════════════════════════════════════════════════════════════════════

def load_vehicle_pool() -> list[FmVehicle]:
    """Load all government vehicles from DB as fleet management Pydantic objects."""
    db = _db()
    try:
        vehicles = db.query(DbVehicle).all()
        result = [_db_vehicle_to_fm(v) for v in vehicles]
        log.info(f"[DB] Loaded {len(result)} vehicles from DB")
        return result
    except Exception as exc:
        log.error(f"[DB] load_vehicle_pool failed: {exc}")
        return []
    finally:
        db.close()


def load_driver_pool() -> list[FmDriver]:
    """Load all drivers from DB as fleet management Pydantic objects."""
    db = _db()
    try:
        drivers = db.query(DbDriver).all()
        result = [_db_driver_to_fm(d) for d in drivers]
        log.info(f"[DB] Loaded {len(result)} drivers from DB")
        return result
    except Exception as exc:
        log.error(f"[DB] load_driver_pool failed: {exc}")
        return []
    finally:
        db.close()


def load_user_pool(role: Optional[str] = None) -> list[FmUser]:
    """
    Load users from DB, optionally filtered by role.
    role: "employee", "admin_manager", "fleet_manager", "driver", or None (all).
    """
    db = _db()
    try:
        q = db.query(DbUser).filter(DbUser.is_active == True)
        if role:
            q = q.filter(DbUser.role == role)
        users = q.all()
        result = [_db_user_to_fm(u) for u in users]
        log.info(f"[DB] Loaded {len(result)} users (role={role}) from DB")
        return result
    except Exception as exc:
        log.error(f"[DB] load_user_pool failed: {exc}")
        return []
    finally:
        db.close()


def load_trip_requests(active_only: bool = True) -> list[FmTrip]:
    """
    Load trip requests from DB.
    active_only=True returns all non-completed, non-cancelled trips.
    """
    db = _db()
    try:
        q = db.query(DbTrip)
        if active_only:
            q = q.filter(DbTrip.status.notin_(["completed", "cancelled", "rejected"]))
        trips = q.order_by(DbTrip.created_at).all()
        result = [_db_trip_to_fm(t) for t in trips]
        log.info(f"[DB] Loaded {len(result)} trip requests from DB")
        return result
    except Exception as exc:
        log.error(f"[DB] load_trip_requests failed: {exc}")
        return []
    finally:
        db.close()


def load_tokens(active_only: bool = True) -> list[FmToken]:
    """Load trip tokens from DB."""
    db = _db()
    try:
        q = db.query(DbToken)
        if active_only:
            q = q.filter(DbToken.is_used == False)
        tokens = q.all()
        result = [_db_token_to_fm(t) for t in tokens]
        log.info(f"[DB] Loaded {len(result)} tokens from DB")
        return result
    except Exception as exc:
        log.error(f"[DB] load_tokens failed: {exc}")
        return []
    finally:
        db.close()


def load_maintenance_tasks(open_only: bool = True) -> list[FmMaintenanceTask]:
    """Load maintenance tasks from DB as Pydantic models."""
    db = _db()
    try:
        q = db.query(DbMaintenanceTask)
        if open_only:
            q = q.filter(DbMaintenanceTask.is_open == True)
        tasks = q.all()
        result = []
        for t in tasks:
            try:
                # Map DB status to service enum
                status_map = {
                    "open": TaskStatus.OPEN, "in_progress": TaskStatus.IN_PROGRESS,
                    "completed": TaskStatus.COMPLETED, "upcoming": TaskStatus.OPEN,
                    "due": TaskStatus.OPEN, "overdue": TaskStatus.OPEN,
                }
                status = status_map.get(str(t.status).lower(), TaskStatus.OPEN)
                # Map DB task type to service enum
                type_map = {
                    "scheduled_service": TaskType.SCHEDULED_SERVICE,
                    "driver_hours":      TaskType.DRIVER_HOURS,
                    "inspection":        TaskType.INSPECTION,
                    "repair":            TaskType.REPAIR,
                    "oil_service":       TaskType.SCHEDULED_SERVICE,
                    "major_service":     TaskType.REPAIR,
                    "safety_inspection": TaskType.INSPECTION,
                    "tyre_check":        TaskType.INSPECTION,
                    "brake_check":       TaskType.INSPECTION,
                }
                task_type = type_map.get(str(t.maintenance_type).lower(), TaskType.INSPECTION)
                result.append(FmMaintenanceTask(
                    task_id=t.task_id,
                    vehicle_id=t.vehicle_id,
                    driver_id=t.driver_id,
                    task_type=task_type,
                    status=status,
                    km_at_trigger=t.km_at_trigger,
                    created_at=t.created_at or datetime.now(),
                    completed_at=t.completed_at,
                    completed_by=t.completed_by,
                    notes=t.notes,
                ))
            except Exception as inner:
                log.warning(f"[DB] Skipping task {t.task_id}: {inner}")
        log.info(f"[DB] Loaded {len(result)} maintenance tasks from DB")
        return result
    except Exception as exc:
        log.error(f"[DB] load_maintenance_tasks failed: {exc}")
        return []
    finally:
        db.close()


# ══════════════════════════════════════════════════════════════════════════════
# SYNC FUNCTIONS — write state changes back to DB
# ══════════════════════════════════════════════════════════════════════════════

def sync_vehicle_status(vehicle_id: str, status: VehicleStatus) -> None:
    """Write vehicle status change to DB."""
    db = _db()
    try:
        v = db.query(DbVehicle).filter(DbVehicle.vehicle_id == vehicle_id).first()
        if v:
            v.current_status = status.value
            v.updated_at = datetime.now()
            db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] sync_vehicle_status({vehicle_id}, {status}) failed: {exc}")
    finally:
        db.close()


def sync_vehicle_odometer(vehicle_id: str, odometer_km: float,
                           readiness_score: float) -> None:
    """Write odometer and readiness score to DB."""
    db = _db()
    try:
        v = db.query(DbVehicle).filter(DbVehicle.vehicle_id == vehicle_id).first()
        if v:
            v.odometer_km = odometer_km
            v.readiness_score = readiness_score
            v.updated_at = datetime.now()
            db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] sync_vehicle_odometer({vehicle_id}) failed: {exc}")
    finally:
        db.close()


def sync_vehicle_service(vehicle_id: str, last_service_date: datetime,
                          last_service_odometer_km: float, readiness_score: float) -> None:
    """Write post-service state to DB."""
    db = _db()
    try:
        v = db.query(DbVehicle).filter(DbVehicle.vehicle_id == vehicle_id).first()
        if v:
            v.last_service_date = last_service_date
            v.last_service_odometer_km = last_service_odometer_km
            v.readiness_score = readiness_score
            v.updated_at = datetime.now()
            db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] sync_vehicle_service({vehicle_id}) failed: {exc}")
    finally:
        db.close()


def sync_driver_status(driver_id: str, status: DriverStatus,
                        current_vehicle_id: Optional[str] = None) -> None:
    """Write driver status change to DB."""
    db = _db()
    try:
        d = db.query(DbDriver).filter(DbDriver.driver_id == driver_id).first()
        if d:
            d.status = status.value
            d.current_vehicle_id = current_vehicle_id
            d.updated_at = datetime.now()
            db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] sync_driver_status({driver_id}, {status}) failed: {exc}")
    finally:
        db.close()


def sync_driver_hours(driver_id: str, hours: float,
                       period_start: datetime) -> None:
    """Write driver hours accumulation to DB."""
    db = _db()
    try:
        d = db.query(DbDriver).filter(DbDriver.driver_id == driver_id).first()
        if d:
            d.hours_driven_this_period = hours
            d.hours_period_start = period_start
            d.updated_at = datetime.now()
            db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] sync_driver_hours({driver_id}) failed: {exc}")
    finally:
        db.close()


def persist_trip(trip: FmTrip) -> None:
    """Upsert a fleet management TripRequest into the DB trips table."""
    db = _db()
    try:
        existing = db.query(DbTrip).filter(DbTrip.trip_id == trip.request_id).first()
        if existing:
            existing.status            = trip.status.value
            existing.approved_by       = trip.approved_by
            existing.approved_at       = trip.approved_at
            existing.rejection_reason  = trip.rejection_reason
            existing.assigned_vehicle_id = trip.assigned_vehicle_id
            existing.assigned_driver_id  = trip.assigned_driver_id
            existing.allocated_by      = trip.allocated_by
            existing.allocated_at      = trip.allocated_at
            existing.token_id          = trip.token_id
            existing.priority_score    = trip.priority_score
            existing.terrain_difficulty_score = trip.terrain_difficulty_score
            existing.vehicle_hint      = trip.vehicle_hint
            existing.started_at        = trip.started_at
            existing.arrived_at        = trip.arrived_at
            existing.completed_at      = trip.completed_at
            existing.updated_at        = datetime.now()
        else:
            # Look up ministry_id from the user
            user = db.query(DbUser.ministry_id).filter(DbUser.user_id == trip.user_id).first()
            mid  = user.ministry_id if user else None
            db.add(DbTrip(
                trip_id=trip.request_id,
                user_id=trip.user_id,
                ministry_id=mid,
                pickup_location=trip.pickup_location,
                destination=trip.destination,
                trip_date=trip.trip_date,
                purpose=trip.purpose,
                passengers=trip.passengers,
                status=trip.status.value,
                approved_by=trip.approved_by,
                approved_at=trip.approved_at,
                rejection_reason=trip.rejection_reason,
                assigned_vehicle_id=trip.assigned_vehicle_id,
                assigned_driver_id=trip.assigned_driver_id,
                allocated_by=trip.allocated_by,
                allocated_at=trip.allocated_at,
                token_id=trip.token_id,
                priority_score=trip.priority_score,
                terrain_difficulty_score=trip.terrain_difficulty_score,
                vehicle_hint=trip.vehicle_hint,
                started_at=trip.started_at,
                arrived_at=trip.arrived_at,
                completed_at=trip.completed_at,
                created_at=datetime.now(),
            ))
        db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] persist_trip({trip.request_id}) failed: {exc}")
    finally:
        db.close()


def persist_token(token: FmToken) -> None:
    """Upsert a trip token into the DB."""
    db = _db()
    try:
        existing = db.query(DbToken).filter(DbToken.token_id == token.token_id).first()
        if existing:
            existing.is_used   = token.is_used
            existing.used_at   = datetime.now() if token.is_used else None
        else:
            db.add(DbToken(
                token_id=token.token_id,
                trip_id=token.trip_id,
                token_value=token.token_value,
                mode=token.mode.value,
                issued_at=token.issued_at,
                expires_at=token.expires_at,
                is_used=token.is_used,
            ))
        db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] persist_token({token.token_id}) failed: {exc}")
    finally:
        db.close()


def persist_maintenance_task(task: FmMaintenanceTask) -> None:
    """Upsert a maintenance task into the DB."""
    db = _db()
    try:
        existing = db.query(DbMaintenanceTask).filter(
            DbMaintenanceTask.task_id == task.task_id).first()
        if existing:
            existing.status       = task.status.value
            existing.is_open      = task.status != TaskStatus.COMPLETED
            existing.completed_at = task.completed_at
            existing.completed_by = task.completed_by
            existing.notes        = task.notes
        else:
            # Map service enum back to DB enum value
            type_map = {
                TaskType.SCHEDULED_SERVICE:  "scheduled_service",
                TaskType.DRIVER_HOURS:       "driver_hours",
                TaskType.INSPECTION:         "inspection",
                TaskType.REPAIR:             "repair",
            }
            db.add(DbMaintenanceTask(
                task_id=task.task_id,
                vehicle_id=task.vehicle_id,
                maintenance_type=type_map.get(task.task_type, "inspection"),
                status=task.status.value,
                km_at_trigger=task.km_at_trigger,
                threshold_km=task.threshold_km,
                is_open=task.status != TaskStatus.COMPLETED,
                created_at=task.created_at or datetime.now(),
                completed_at=task.completed_at,
                completed_by=task.completed_by,
                notes=task.notes,
            ))
        db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] persist_maintenance_task({task.task_id}) failed: {exc}")
    finally:
        db.close()


def persist_maintenance_record(record: FmMaintenanceRecord) -> None:
    """Insert a completed maintenance record into the DB."""
    db = _db()
    try:
        # Check vehicle exists
        v = db.query(DbVehicle.vehicle_id).filter(
            DbVehicle.vehicle_id == record.vehicle_id).first()
        if not v:
            log.warning(f"[DB] persist_maintenance_record: vehicle {record.vehicle_id} not found")
            return
        db.add(DbMaintenanceRecord(
            record_id=record.record_id,
            task_id=record.task_id if hasattr(record, "task_id") else None,
            vehicle_id=record.vehicle_id,
            task_type=record.task_type.value if hasattr(record.task_type, "value") else str(record.task_type),
            completed_by=record.completed_by,
            completed_at=record.completed_at or datetime.now(),
            km_at_service=record.km_at_service,
            notes=record.notes,
        ))
        db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] persist_maintenance_record failed: {exc}")
    finally:
        db.close()

def load_billing_records():
    """Load all billing records from database."""
    from database.schema import SessionLocal, BillingRecord as DbBillingRecord
    from billing_service.models import BillingRecord, BillingCategory, DistanceMethod
    
    db = SessionLocal()
    try:
        db_records = db.query(DbBillingRecord).all()
        records = []
        for r in db_records:
            records.append(BillingRecord(
                billing_id=r.billing_id,
                trip_id=r.trip_id,
                ministry_id=r.ministry_id,
                employee_id=r.employee_id,
                vehicle_id=r.vehicle_id,
                vehicle_type=r.vehicle_type,
                driver_id=r.driver_id,
                is_private_provider=r.is_private_provider,
                pickup_district=r.pickup_district,
                destination_district=r.destination_district,
                district_route=r.district_route,
                start_km=r.start_km,
                end_km=r.end_km,
                distance_km=r.distance_km,
                distance_method=r.distance_method,
                rate_per_km=r.rate_per_km,
                trip_cost_lsl=r.trip_cost_lsl,
                provider_payout_lsl=r.provider_payout_lsl,
                category=r.category,
                is_deluxe=r.is_deluxe,
                deluxe_multiplier=r.deluxe_multiplier,
                fiscal_year=r.fiscal_year,
                billed_at=r.billed_at,
            ))
        return records
    finally:
        db.close()

def persist_billing_record(record):
    """Save a billing record to database."""
    from database.schema import SessionLocal, BillingRecord as DbBillingRecord
    
    db = SessionLocal()
    try:
        db_record = DbBillingRecord(
            billing_id=record.billing_id,
            trip_id=record.trip_id,
            ministry_id=record.ministry_id,
            employee_id=record.employee_id,
            vehicle_id=record.vehicle_id,
            vehicle_type=record.vehicle_type,
            driver_id=record.driver_id,
            is_private_provider=record.is_private_provider,
            pickup_district=record.pickup_district,
            destination_district=record.destination_district,
            district_route=record.district_route,
            start_km=record.start_km,
            end_km=record.end_km,
            distance_km=record.distance_km,
            distance_method=record.distance_method,
            rate_per_km=record.rate_per_km,
            trip_cost_lsl=record.trip_cost_lsl,
            provider_payout_lsl=record.provider_payout_lsl,
            category=record.category,
            is_deluxe=record.is_deluxe,
            deluxe_multiplier=record.deluxe_multiplier,
            fiscal_year=record.fiscal_year,
            billed_at=record.billed_at,
        )
        db.add(db_record)
        db.commit()
    finally:
        db.close()


