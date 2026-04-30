"""
fleet_management/engines/routine_trips_engine.py
--------------------------------------------------
Pre-approved routine trip templates.

Regular trip:  routine_trip_id = None    → needs Admin Manager approval
Routine trip:  routine_trip_id = "RT-XX" → auto-approved, goes straight to allocation

Templates are now persisted in the DB (routine_templates table) so they
survive server restarts. ROUTINE_TEMPLATES list is kept as an in-memory
cache but is always seeded from DB on first access.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from fleet_management.models import TripRequest, TripStatus
from fleet_management.engines.trip_request_processor import (
    TRIP_REQUESTS, EMPLOYEES, _generate_request_id,
)
from fleet_management.engines.heuristic_allocation_engine import FLEET_MANAGERS
from fleet_management.engines.notification_helper import notify

# In-memory cache — populated from DB on first call to get_all_templates()
ROUTINE_TEMPLATES: list[dict] = []
_TEMPLATES_LOADED = False


def _gen_tid() -> str:
    return f"RT-{uuid4().hex[:6].upper()}"


def _load_templates_from_db():
    """Load all templates from DB into the in-memory cache."""
    global _TEMPLATES_LOADED
    try:
        from database.schema import SessionLocal, RoutineTemplate
        db = SessionLocal()
        try:
            rows = db.query(RoutineTemplate).all()
            ROUTINE_TEMPLATES.clear()
            for r in rows:
                ROUTINE_TEMPLATES.append({
                    "template_id":           r.template_id,
                    "ministry_id":           r.ministry_id,
                    "created_by":            r.created_by,
                    "name":                  r.name,
                    "description":           r.description or "",
                    "pickup_district":       r.pickup_district,
                    "destination_district":  r.destination_district,
                    "destination_hint":      r.destination_hint,
                    "purpose_template":      r.purpose_template,
                    "default_passengers":    r.default_passengers,
                    "max_passengers":        r.max_passengers,
                    "vehicle_hint_override": r.vehicle_hint_override,
                    "allowed_user_ids":      r.allowed_user_ids or [],
                    "is_active":             r.is_active,
                    "created_at":            r.created_at.isoformat() if r.created_at else datetime.now(tz=timezone.utc).isoformat(),
                    "use_count":             r.use_count,
                })
            _TEMPLATES_LOADED = True
        finally:
            db.close()
    except Exception as e:
        import logging
        logging.getLogger("routine_trips").warning(f"[RoutineTrips] Could not load templates from DB: {e}")
        _TEMPLATES_LOADED = True  # Don't retry on every call if DB is unavailable


def _save_template_to_db(template: dict):
    """Persist a new template to the DB."""
    try:
        from database.schema import SessionLocal, RoutineTemplate
        db = SessionLocal()
        try:
            row = RoutineTemplate(
                template_id          = template["template_id"],
                ministry_id          = template["ministry_id"],
                created_by           = template["created_by"],
                name                 = template["name"],
                description          = template.get("description", ""),
                pickup_district      = template.get("pickup_district", "maseru"),
                destination_district = template["destination_district"],
                destination_hint     = template["destination_hint"],
                purpose_template     = template["purpose_template"],
                default_passengers   = template.get("default_passengers", 1),
                max_passengers       = template.get("max_passengers", 4),
                vehicle_hint_override= template.get("vehicle_hint_override"),
                allowed_user_ids     = template.get("allowed_user_ids", []),
                is_active            = True,
                use_count            = 0,
            )
            db.add(row)
            db.commit()
        finally:
            db.close()
    except Exception as e:
        import logging
        logging.getLogger("routine_trips").error(f"[RoutineTrips] Failed to save template to DB: {e}")


def _update_template_in_db(template_id: str, updates: dict):
    """Update specific fields of a template in the DB."""
    try:
        from database.schema import SessionLocal, RoutineTemplate
        db = SessionLocal()
        try:
            row = db.query(RoutineTemplate).filter(RoutineTemplate.template_id == template_id).first()
            if row:
                for k, v in updates.items():
                    if hasattr(row, k):
                        setattr(row, k, v)
                db.commit()
        finally:
            db.close()
    except Exception as e:
        import logging
        logging.getLogger("routine_trips").error(f"[RoutineTrips] Failed to update template in DB: {e}")


def _get_template(template_id: str) -> Optional[dict]:
    if not _TEMPLATES_LOADED:
        _load_templates_from_db()
    return next((t for t in ROUTINE_TEMPLATES if t["template_id"] == template_id), None)


def get_all_templates(ministry_id: Optional[str] = None) -> list[dict]:
    """Returns all active templates, optionally filtered by ministry. Loads from DB if needed."""
    if not _TEMPLATES_LOADED:
        _load_templates_from_db()
    return [
        t for t in ROUTINE_TEMPLATES
        if t["is_active"] and (ministry_id is None or t["ministry_id"] == ministry_id)
    ]


def create_template(data: dict) -> dict:
    """Admin Manager creates a pre-approved routine trip template."""
    if not _TEMPLATES_LOADED:
        _load_templates_from_db()

    required = ["ministry_id", "admin_id", "name", "destination_district",
                "destination_hint", "purpose_template"]
    errors = [f"'{f}' is required" for f in required if not data.get(f)]
    if errors:
        return {"success": False, "errors": errors}

    template = {
        "template_id":           _gen_tid(),
        "ministry_id":           data["ministry_id"],
        "created_by":            data["admin_id"],
        "name":                  data["name"],
        "description":           data.get("description", ""),
        "pickup_district":       data.get("pickup_district", "maseru"),
        "destination_district":  data["destination_district"],
        "destination_hint":      data["destination_hint"],
        "purpose_template":      data["purpose_template"],
        "default_passengers":    int(data.get("default_passengers", 1)),
        "max_passengers":        int(data.get("max_passengers", 4)),
        "vehicle_hint_override": data.get("vehicle_hint_override"),
        "allowed_user_ids":      data.get("allowed_user_ids", []),
        "is_active":             True,
        "created_at":            datetime.now(tz=timezone.utc).isoformat(),
        "use_count":             0,
    }
    ROUTINE_TEMPLATES.append(template)
    _save_template_to_db(template)  # ← persist to DB

    return {
        "success": True, "template_id": template["template_id"],
        "name": template["name"], "ministry_id": template["ministry_id"],
        "message": f"Template '{template['name']}' created. Employees can now submit without approval.",
    }


def deactivate_template(template_id: str, admin_id: str) -> dict:
    """Admin Manager deactivates a template."""
    t = _get_template(template_id)
    if not t:
        return {"success": False, "errors": [f"Template '{template_id}' not found."]}
    if not t["is_active"]:
        return {"success": False, "errors": [f"Template '{template_id}' is already inactive."]}
    t["is_active"] = False
    _update_template_in_db(template_id, {"is_active": False})  # ← persist to DB
    return {"success": True, "template_id": template_id, "message": f"Template '{t['name']}' deactivated."}


def submit_routine_trip(data: dict) -> dict:
    """
    Employee submits a trip from a template.
    Trip is created as APPROVED and immediately allocated — no admin step.
    routine_trip_id is set so the frontend shows the ★ badge.
    """
    template_id = data.get("template_id")
    user_id     = data.get("user_id")
    trip_date   = data.get("trip_date")

    if not template_id: return {"success": False, "errors": ["template_id is required."]}
    if not user_id:     return {"success": False, "errors": ["user_id is required."]}
    if not trip_date:   return {"success": False, "errors": ["trip_date is required."]}

    t = _get_template(template_id)
    if not t:          return {"success": False, "errors": [f"Template '{template_id}' not found."]}
    if not t["is_active"]: return {"success": False, "errors": [f"Template '{template_id}' is inactive."]}

    employee = next((e for e in EMPLOYEES if e.user_id == user_id), None)
    if not employee:
        # Fall back to DB if not in memory pool
        try:
            from database.schema import SessionLocal, User as DbUser
            db = SessionLocal()
            try:
                u = db.query(DbUser).filter(DbUser.user_id == user_id, DbUser.is_active == True).first()
                if u:
                    # Create a minimal stand-in so the checks below pass
                    class _EmpProxy:
                        pass
                    employee = _EmpProxy()
                    employee.user_id = u.user_id
                    employee.ministry_id = u.ministry_id
            finally:
                db.close()
        except Exception:
            pass
    if not employee:
        return {"success": False, "errors": [f"Employee '{user_id}' not found."]}
    if employee.ministry_id != t["ministry_id"]:
        return {"success": False, "errors": ["Employee does not belong to this template's ministry."]}
    if t["allowed_user_ids"] and user_id not in t["allowed_user_ids"]:
        return {"success": False, "errors": ["Employee is not authorised to use this template."]}

    passengers = int(data.get("passengers", t["default_passengers"]))
    if passengers > t["max_passengers"]:
        return {"success": False, "errors": [f"Max passengers for this template is {t['max_passengers']}."]}

    # Parse trip_date
    if isinstance(trip_date, str):
        try:
            trip_date = datetime.fromisoformat(trip_date.replace("Z", "+00:00"))
        except ValueError:
            return {"success": False, "errors": ["Invalid trip_date format."]}

    notes   = data.get("notes", "")
    purpose = t["purpose_template"] + (f" — {notes}" if notes else "")

    # Create trip as APPROVED — skip PENDING entirely
    trip = TripRequest(
        request_id           = _generate_request_id(),
        user_id              = user_id,
        pickup_location      = f"{t['pickup_district'].title()} (routine)",
        destination          = t["destination_hint"],
        pickup_district      = t["pickup_district"],
        destination_district = t["destination_district"],
        trip_date            = trip_date,
        purpose              = purpose,
        passengers           = passengers,
        status               = TripStatus.APPROVED,
        routine_trip_id      = template_id,
        approved_by          = f"AUTO:{template_id}",
        approved_at          = datetime.now(tz=timezone.utc),
        created_at           = datetime.now(tz=timezone.utc),
    )

    # Apply vehicle hint — use override if set, otherwise derive from destination district TDS
    if t.get("vehicle_hint_override"):
        trip.vehicle_hint = t["vehicle_hint_override"]
    else:
        try:
            from gis_service.engines.vehicle_suitability_mapping_module import map_to_vehicle_hint
            DISTRICT_TDS = {
                "maseru": 0.15, "berea": 0.35, "leribe": 0.30, "mafeteng": 0.28,
                "mohale's hoek": 0.50, "quthing": 0.62, "qacha's nek": 0.72,
                "mokhotlong": 0.64, "thaba-tseka": 0.61, "butha-buthe": 0.45,
            }
            dest = t["destination_district"].lower()
            tds  = DISTRICT_TDS.get(dest, 0.30)
            trip.terrain_difficulty_score = tds
            trip.vehicle_hint = map_to_vehicle_hint(tds).value
        except Exception:
            pass

    TRIP_REQUESTS.append(trip)
    t["use_count"] += 1
    _update_template_in_db(template_id, {"use_count": t["use_count"]})  # ← keep count in sync

    # Trigger auto-allocation directly
    from fleet_management.engines.allocation_utils import (
        select_best_vehicle, select_best_driver, commit_allocation,
    )
    from fleet_management.engines.token_generator_engine import issue_token
    from fleet_management.engines.standby_market_engine import escalate_to_standby
    from fleet_management.engines.heuristic_allocation_engine import VEHICLE_POOL, DRIVER_POOL

    vehicle = select_best_vehicle(trip, VEHICLE_POOL)
    driver  = select_best_driver(DRIVER_POOL)

    if not vehicle:
        standby = escalate_to_standby(trip.request_id, -29.3167, 27.4833)
        if standby["success"]:
            trip.status   = TripStatus.ALLOCATED
            token         = issue_token(trip.request_id)
            trip.token_id = token["token_id"]
            return {
                "success": True, "trip_id": trip.request_id,
                "status": trip.status.value, "routine": True,
                "template": t["name"], "allocation": standby,
                "message": "★ Routine trip auto-approved. Escalated to standby provider.",
            }
        return {
            "success": True, "trip_id": trip.request_id,
            "status": trip.status.value, "routine": True,
            "template": t["name"], "allocation": None,
            "message": "★ Routine trip auto-approved. Awaiting fleet availability.",
        }

    if not driver:
        return {
            "success": True, "trip_id": trip.request_id,
            "status": trip.status.value, "routine": True,
            "template": t["name"], "allocation": None,
            "message": "★ Routine trip auto-approved. No driver available — Fleet Manager notified.",
        }

    commit_allocation(trip, vehicle, driver, allocated_by=f"AUTO:{template_id}")
    token         = issue_token(trip.request_id)
    trip.token_id = token["token_id"]

    notify(
        recipient_id = user_id,
        message_type = "trip_allocated",
        message      = f"★ Your routine trip to {t['destination_hint']} has been auto-approved "
                       f"and allocated. Vehicle: {vehicle.registration_number}, "
                       f"Driver: {driver.name}. Collect your token to proceed.",
        trip_id      = trip.request_id,
    )
    notify(
        recipient_id = driver.driver_id,
        message_type = "trip_allocated",
        message      = f"You have been assigned a routine trip to {t['destination_hint']}. "
                       f"Vehicle: {vehicle.registration_number}. "
                       f"Ask the employee for their authentication token to start.",
        trip_id      = trip.request_id,
    )

    return {
        "success": True, "trip_id": trip.request_id,
        "status": trip.status.value, "routine": True,
        "template": t["name"],
        "allocation": {
            "vehicle_id": vehicle.vehicle_id,
            "driver_id":  driver.driver_id,
            "token_id":   trip.token_id,
        },
        "message": f"★ Routine trip auto-approved and allocated. "
                   f"Vehicle: {vehicle.registration_number}, Driver: {driver.name}.",
    }