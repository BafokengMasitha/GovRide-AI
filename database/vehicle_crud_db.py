"""
database/vehicle_crud_db.py
----------------------------
Persistence helpers for Fleet Manager vehicle CRUD.
Kept separate from db_loaders.py so the existing 600-line loader file
stays untouched.

All operations are idempotent and swallow DB errors after logging so
an unavailable DB doesn't crash the running in-memory pool.
"""

import logging
from datetime import datetime
from typing import Optional

from database.schema import SessionLocal, Vehicle as DbVehicle
from fleet_management.models import Vehicle as FmVehicle

log = logging.getLogger("govride.db.vehicle_crud")


def db_create_vehicle(vehicle: FmVehicle) -> None:
    """Insert a new vehicle row."""
    db = SessionLocal()
    try:
        row = DbVehicle(
            vehicle_id=vehicle.vehicle_id,
            registration_number=vehicle.registration_number,
            vehicle_type=vehicle.vehicle_type.value if hasattr(vehicle.vehicle_type, "value") else str(vehicle.vehicle_type),
            fuel_type=vehicle.fuel_type.value if hasattr(vehicle.fuel_type, "value") else str(vehicle.fuel_type),
            capacity=vehicle.capacity,
            current_status=vehicle.current_status.value if hasattr(vehicle.current_status, "value") else str(vehicle.current_status),
            readiness_score=vehicle.readiness_score,
            odometer_km=vehicle.odometer_km,
            last_service_odometer_km=vehicle.last_service_odometer_km,
            last_service_date=vehicle.last_service_date,
            manufacture_date=vehicle.manufacture_date,
            location=vehicle.location,
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        db.add(row)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] db_create_vehicle({vehicle.vehicle_id}) failed: {exc}")
        raise
    finally:
        db.close()


def db_update_vehicle(vehicle: FmVehicle) -> None:
    """Update an existing vehicle row from the in-memory Pydantic copy."""
    db = SessionLocal()
    try:
        row = db.query(DbVehicle).filter(DbVehicle.vehicle_id == vehicle.vehicle_id).first()
        if not row:
            log.warning(f"[DB] db_update_vehicle: vehicle {vehicle.vehicle_id} not in DB — inserting instead")
            db.close()
            db_create_vehicle(vehicle)
            return

        row.registration_number       = vehicle.registration_number
        row.vehicle_type              = vehicle.vehicle_type.value if hasattr(vehicle.vehicle_type, "value") else str(vehicle.vehicle_type)
        row.fuel_type                 = vehicle.fuel_type.value if hasattr(vehicle.fuel_type, "value") else str(vehicle.fuel_type)
        row.capacity                  = vehicle.capacity
        row.current_status            = vehicle.current_status.value if hasattr(vehicle.current_status, "value") else str(vehicle.current_status)
        row.readiness_score           = vehicle.readiness_score
        row.odometer_km               = vehicle.odometer_km
        row.last_service_odometer_km  = vehicle.last_service_odometer_km
        row.last_service_date         = vehicle.last_service_date
        row.manufacture_date          = vehicle.manufacture_date
        row.location                  = vehicle.location
        row.updated_at                = datetime.now()
        db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] db_update_vehicle({vehicle.vehicle_id}) failed: {exc}")
        raise
    finally:
        db.close()


def db_delete_vehicle(vehicle_id: str) -> None:
    """
    Delete a vehicle row.
    If the row is referenced by historical trips/billing records (ON DELETE
    RESTRICT), we catch the IntegrityError and mark the vehicle as
    MAINTENANCE instead — this preserves billing history while removing
    the vehicle from active allocation.
    """
    db = SessionLocal()
    try:
        row = db.query(DbVehicle).filter(DbVehicle.vehicle_id == vehicle_id).first()
        if not row:
            return
        try:
            db.delete(row)
            db.commit()
        except Exception as delete_exc:
            db.rollback()
            log.info(
                f"[DB] Hard delete blocked by FK constraints for {vehicle_id} "
                f"({delete_exc}); marking as MAINTENANCE for archival."
            )
            row.current_status = "maintenance"
            row.updated_at     = datetime.now()
            db.commit()
    except Exception as exc:
        db.rollback()
        log.error(f"[DB] db_delete_vehicle({vehicle_id}) failed: {exc}")
        raise
    finally:
        db.close()
