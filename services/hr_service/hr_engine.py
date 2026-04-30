"""
hr_service/hr_engine.py
------------------------
User management engine for HR employees.
"""

import logging
import hmac
import hashlib
from datetime import datetime
from typing import Optional
from uuid import uuid4

from fleet_management.models import (
    User, UserRole, EmployeeCategory, Driver, DriverStatus
)

logger = logging.getLogger(__name__)


# ===========================================================================
# SQLALCHEMY COLUMN CAST HELPERS
# Pylance cannot evaluate SQLAlchemy Column descriptors as Python primitives.
# These helpers cast them safely without affecting runtime behaviour.
# ===========================================================================

def _b(val) -> bool:
    """Cast SQLAlchemy Column bool to Python bool."""
    return bool(val)

def _s(val) -> str:
    """Cast SQLAlchemy Column str to Python str."""
    return str(val) if val is not None else ""


# ===========================================================================
# HELPERS
# ===========================================================================

def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def _generate_user_id(role: UserRole) -> str:
    prefix = {
        UserRole.EMPLOYEE:         "U",
        UserRole.HR_EMPLOYEE:      "H",
        UserRole.ADMIN_MANAGER:    "A",
        UserRole.FLEET_MANAGER:    "F",
        UserRole.DRIVER:           "D",
        UserRole.STANDBY_PROVIDER: "SP",
        UserRole.SYSTEM_ADMIN:     "SA",
    }.get(role, "U")
    return f"{prefix}{uuid4().hex[:6].upper()}"


def _get_all_auth_users():
    from auth.auth_service import AUTH_USERS
    return AUTH_USERS


def _get_auth_user_class():
    from auth.auth_service import AuthUser
    return AuthUser


def _get_caller_ministry(caller_id: str) -> Optional[str]:
    """
    Look up the HR caller's ministry_id from the DB.
    Always tries the DB first — the in-memory AUTH_USERS pool is only
    populated after a full login cycle and may be empty at cold boot,
    which caused the ministry filter to be silently skipped.
    Returns None only if the user genuinely has no ministry assigned.
    """
    # Primary: DB is the source of truth
    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            u = db.query(DbUser).filter(DbUser.user_id == caller_id).first()
            if u is not None:
                return str(u.ministry_id) if u.ministry_id is not None else None
        finally:
            db.close()
    except Exception as exc:
        logger.warning(f"[HREngine] DB ministry lookup failed for {caller_id}: {exc}")

    # Fallback: in-memory AUTH_USERS (populated after login)
    try:
        auth_users = _get_all_auth_users()
        u = next((u for u in auth_users if u.user_id == caller_id), None)
        if u is not None:
            return u.ministry_id if u.ministry_id else None
    except Exception:
        pass

    return None


# ===========================================================================
# LIST
# ===========================================================================

def list_ministry_users(caller_id: str) -> list[dict]:
    """
    Returns all users belonging to the HR employee's own ministry.

    Scoping rules:
    - ministry staff (employee, hr_employee, admin_manager): shown only
      if ministry_id matches the caller's ministry exactly.
    - drivers and fleet_managers: shown regardless of ministry, because
      drivers are not ministry-assigned and the fleet manager is global.
    - If ministry_id cannot be determined (e.g. caller has no ministry),
      returns an empty list rather than leaking all users.
    """
    from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS

    ministry_id = _get_caller_ministry(caller_id)

    if not ministry_id:
        logger.warning(
            f"[HREngine] list_ministry_users: could not resolve ministry for caller {caller_id}. "
            "Returning empty list to prevent data leakage."
        )
        return []

    try:
        from database.schema import SessionLocal, User as DbUser
        from sqlalchemy import or_
        db = SessionLocal()
        try:
            # Include:
            # (a) anyone directly assigned to this ministry
            # (b) drivers — they are fleet-wide resources, not ministry-specific
            # (c) fleet_manager — global role, useful for HR to see
            db_users = db.query(DbUser).filter(
                or_(
                    DbUser.ministry_id == ministry_id,
                    DbUser.role == "driver",
                    DbUser.role == "fleet_manager",
                )
            ).all()
        finally:
            db.close()

        result = []
        for u in db_users:
            extra = {}
            if _s(u.role) == "driver":
                # Match on driver_id field (User.driver_id) or user_id fallback
                did = str(u.driver_id) if u.driver_id else u.user_id
                driver = next((d for d in DRIVER_POOL if d.driver_id == did), None)
                if driver:
                    extra = {
                        "license_number":           driver.license_number,
                        "hours_driven_this_period": driver.hours_driven_this_period,
                        "driver_status":            driver.status.value,
                        "district":                 getattr(driver, "district", None),
                    }
            result.append({
                "user_id":     _s(u.user_id),
                "name":        _s(u.name),
                "email":       _s(u.email),
                "role":        _s(u.role),
                "ministry_id": _s(u.ministry_id) if u.ministry_id else None,
                "category":    _s(u.priority_tier) if u.priority_tier else None,
                "is_active":   _b(u.is_active),
                **extra,
            })

        # Standby providers are global — include them so HR can see the pool
        for p in STANDBY_PROVIDERS:
            result.append({
                "user_id":           p.provider_id,
                "name":              p.name,
                "role":              "standby_provider",
                "ministry_id":       None,
                "is_active":         p.is_available,
                "provider_name":     p.name,
                "driver_name":       p.driver_name,
                "vehicle_type":      p.vehicle_type.value if hasattr(p.vehicle_type, "value") else str(p.vehicle_type),
                "reliability_score": p.reliability_score,
                "phone":             getattr(p, "phone_number", None),
            })

        return result

    except Exception as exc:
        logger.error(f"[HREngine] list_ministry_users failed: {exc}")
        return []


def list_all_users() -> list[dict]:
    from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS

    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            db_users = db.query(DbUser).all()
        finally:
            db.close()

        result = []
        for u in db_users:
            extra = {}
            if _s(u.role) == "driver":
                driver = next((d for d in DRIVER_POOL if d.driver_id == u.user_id), None)
                if driver:
                    extra = {
                        "license_number":           driver.license_number,
                        "hours_driven_this_period": driver.hours_driven_this_period,
                        "driver_status":            driver.status.value,
                    }
            result.append({
                "user_id":     u.user_id,
                "name":        u.name,
                "email":       u.email,
                "role":        u.role,
                "ministry_id": u.ministry_id,
                "category":    u.priority_tier,
                "is_active":   _b(u.is_active),
                **extra,
            })

        for p in STANDBY_PROVIDERS:
            result.append({
                "user_id":           p.provider_id,
                "name":              p.name,
                "role":              "standby_provider",
                "ministry_id":       None,
                "is_active":         p.is_available,
                "vehicle_type":      p.vehicle_type.value if hasattr(p.vehicle_type, 'value') else str(p.vehicle_type),
                "reliability_score": p.reliability_score,
            })

        return result

    except Exception as exc:
        logger.error(f"[HREngine] list_all_users failed: {exc}")
        auth_users = _get_all_auth_users()
        return [{
            "user_id":     u.user_id,
            "name":        u.name,
            "email":       u.email,
            "role":        u.role.value,
            "ministry_id": u.ministry_id,
            "category":    u.category,
            "is_active":   u.is_active,
        } for u in auth_users]


# ===========================================================================
# CREATE
# ===========================================================================

def create_user(data: dict, created_by: str) -> dict:
    errors = []
    if not data.get("name"):        errors.append("Name is required.")
    if not data.get("email"):       errors.append("Email is required.")
    if not data.get("password"):    errors.append("Password is required.")
    if not data.get("role"):        errors.append("Role is required.")
    if errors:
        return {"success": False, "errors": errors}

    try:
        role = UserRole(data["role"])
    except ValueError:
        return {"success": False, "errors": [f"Invalid role: {data['role']}"]}

    if role == UserRole.SYSTEM_ADMIN:
        return {"success": False, "errors": ["Cannot create System Administrator accounts."]}
    if role == UserRole.FLEET_MANAGER:
        return {"success": False, "errors": ["Fleet Manager accounts are created by system administrators only."]}

    caller_ministry = _get_caller_ministry(created_by)
    target_ministry = data.get("ministry_id")

    if role not in (UserRole.DRIVER, UserRole.STANDBY_PROVIDER):
        if not target_ministry:
            target_ministry = caller_ministry
        if caller_ministry and target_ministry != caller_ministry:
            return {"success": False, "errors": [
                f"You can only create users for your own ministry ({caller_ministry})."
            ]}

    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            existing = db.query(DbUser).filter(
                DbUser.email.ilike(data["email"].strip())
            ).first()
            if existing:
                return {"success": False, "errors": [f"Email '{data['email']}' is already registered."]}
        finally:
            db.close()
    except Exception as exc:
        logger.warning(f"[HREngine] DB email check failed: {exc}")
        auth_users = _get_all_auth_users()
        if any(u.email.lower() == data["email"].lower() for u in auth_users):
            return {"success": False, "errors": [f"Email '{data['email']}' is already registered."]}

    user_id  = _generate_user_id(role)
    pw_hash  = _hash_password(data["password"])

    category = None
    if role in (UserRole.EMPLOYEE, UserRole.HR_EMPLOYEE):
        cat_val = data.get("category", "C")
        try:
            category = EmployeeCategory(cat_val).value
        except ValueError:
            category = "C"

    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            db_user = DbUser(
                user_id       = user_id,
                name          = data["name"].strip(),
                email         = data["email"].strip().lower(),
                password_hash = pw_hash,
                role          = role.value,
                ministry_id   = target_ministry,
                priority_tier = category,
                is_active     = True,
                created_at    = datetime.now(),
            )
            db.add(db_user)
            db.commit()
        finally:
            db.close()
    except Exception as exc:
        logger.error(f"[HREngine] DB persist failed for {user_id}: {exc}")
        return {"success": False, "errors": [f"Database error: {exc}"]}

    _add_to_in_memory_pool(user_id, role, data, category, target_ministry, pw_hash)

    logger.info(f"[HREngine] User {user_id} ({data['name']}) created as {role.value} by {created_by}")
    return {
        "success": True,
        "user_id": user_id,
        "name":    data["name"],
        "role":    role.value,
        "ministry_id": target_ministry,
        "message": f"User '{data['name']}' created successfully as {role.value.replace('_', ' ').title()}.",
    }


def _add_to_in_memory_pool(user_id, role, data, category, ministry_id, pw_hash):
    try:
        AuthUser = _get_auth_user_class()
        auth_users = _get_all_auth_users()
        driver_id   = user_id if role == UserRole.DRIVER else None
        provider_id = user_id if role == UserRole.STANDBY_PROVIDER else None
        new_auth = AuthUser(
            user_id       = user_id,
            name          = data["name"].strip(),
            email         = data["email"].strip().lower(),
            password_hash = pw_hash,
            role          = role,
            ministry_id   = ministry_id,
            driver_id     = driver_id,
            provider_id   = provider_id,
            category      = category,
        )
        auth_users.append(new_auth)
    except Exception as e:
        logger.warning(f"[HREngine] Auth pool update failed: {e}")

    try:
        if role in (UserRole.EMPLOYEE, UserRole.HR_EMPLOYEE):
            from fleet_management.engines.trip_request_processor import EMPLOYEES
            from fleet_management.models import EmployeeCategory as EC
            EMPLOYEES.append(User(
                user_id     = user_id,
                name        = data["name"].strip(),
                role        = role,
                ministry_id = ministry_id,
                category    = EC(category) if category else None,
            ))
        elif role == UserRole.ADMIN_MANAGER:
            from fleet_management.engines.heuristic_allocation_engine import ADMIN_MANAGERS
            ADMIN_MANAGERS.append(User(
                user_id     = user_id,
                name        = data["name"].strip(),
                role        = role,
                ministry_id = ministry_id,
            ))
        elif role == UserRole.DRIVER:
            from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL
            DRIVER_POOL.append(Driver(
                driver_id      = user_id,
                name           = data["name"].strip(),
                license_number = data.get("license_number", f"LS-DRV-{user_id}"),
                status         = DriverStatus.AVAILABLE,
                phone          = data.get("phone"),
            ))
        elif role == UserRole.STANDBY_PROVIDER:
            from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS, StandbyProvider
            from fleet_management.models import VehicleType
            vtype = VehicleType.SEDAN
            try:
                vtype = VehicleType(data.get("vehicle_type", "sedan").lower())
            except ValueError:
                pass
            STANDBY_PROVIDERS.append(StandbyProvider(
                provider_id  = user_id,
                name         = data.get("provider_name", data["name"]).strip(),
                driver_name  = data["name"].strip(),
                phone_number = data.get("phone", ""),
                vehicle_type = vtype,
                capacity     = int(data.get("capacity", 4)),
                latitude     = float(data.get("latitude", -29.3167)),
                longitude    = float(data.get("longitude", 27.4833)),
            ))
    except Exception as e:
        logger.warning(f"[HREngine] Fleet pool update failed for {user_id}: {e}")


# ===========================================================================
# EDIT
# ===========================================================================

def edit_user(user_id: str, data: dict, edited_by: str) -> dict:
    caller_ministry = _get_caller_ministry(edited_by)

    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            user = db.query(DbUser).filter(DbUser.user_id == user_id).first()
            if not user:
                return {"success": False, "errors": [f"User '{user_id}' not found."]}
            if _s(user.role) == "system_admin":
                return {"success": False, "errors": ["System Administrator accounts cannot be edited."]}

            if caller_ministry and _s(user.role) not in ("driver", "fleet_manager"):
                if _s(user.ministry_id) != caller_ministry:
                    return {"success": False, "errors": [
                        "You can only edit users within your own ministry."
                    ]}

            if user_id == edited_by and data.get("role") and data["role"] != _s(user.role):
                return {"success": False, "errors": ["You cannot change your own role."]}

            if data.get("email") and data["email"].lower() != _s(user.email).lower():
                clash = db.query(DbUser).filter(
                    DbUser.email.ilike(data["email"].strip()),
                    DbUser.user_id != user_id,
                ).first()
                if clash:
                    return {"success": False, "errors": [f"Email '{data['email']}' is already in use."]}
                setattr(user, "email", data["email"].strip().lower())

            if data.get("name"):
                setattr(user, "name", data["name"].strip())
            if data.get("ministry_id") is not None:
                if caller_ministry and data["ministry_id"] != caller_ministry:
                    return {"success": False, "errors": [
                        "You cannot transfer users to a different ministry."
                    ]}
                setattr(user, "ministry_id", data["ministry_id"])
            if data.get("category") and _s(user.role) in ("employee", "hr_employee"):
                try:
                    setattr(user, "priority_tier", EmployeeCategory(data["category"]).value)
                except ValueError:
                    pass
            if data.get("password"):
                if len(data["password"]) < 6:
                    return {"success": False, "errors": ["Password must be at least 6 characters."]}
                setattr(user, "password_hash", _hash_password(data["password"]))
            if "is_active" in data:
                setattr(user, "is_active", bool(data["is_active"]))

            db.commit()
            name = str(user.name)

        finally:
            db.close()

    except Exception as exc:
        return {"success": False, "errors": [f"Database error: {exc}"]}

    _sync_name_to_pool(user_id, name)
    logger.info(f"[HREngine] User {user_id} updated by {edited_by}")
    return {"success": True, "user_id": user_id, "message": f"User '{name}' updated successfully."}


def _sync_name_to_pool(user_id: str, new_name: str) -> None:
    try:
        from fleet_management.engines.trip_request_processor import EMPLOYEES
        emp = next((e for e in EMPLOYEES if e.user_id == user_id), None)
        if emp:
            emp.name = new_name
            return
        from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL, ADMIN_MANAGERS
        drv = next((d for d in DRIVER_POOL if d.driver_id == user_id), None)
        if drv:
            drv.name = new_name
            return
        adm = next((a for a in ADMIN_MANAGERS if a.user_id == user_id), None)
        if adm:
            adm.name = new_name
    except Exception as e:
        logger.warning(f"[HREngine] Pool sync failed for {user_id}: {e}")


# ===========================================================================
# DEACTIVATE / REACTIVATE
# ===========================================================================

def deactivate_user(user_id: str, deactivated_by: str) -> dict:
    caller_ministry = _get_caller_ministry(deactivated_by)
    if user_id == deactivated_by:
        return {"success": False, "errors": ["You cannot deactivate your own account."]}

    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            user = db.query(DbUser).filter(DbUser.user_id == user_id).first()
            if not user:
                return {"success": False, "errors": [f"User '{user_id}' not found."]}
            if _s(user.role) == "system_admin":
                return {"success": False, "errors": ["System Administrator accounts cannot be deactivated."]}
            if caller_ministry and _s(user.role) not in ("driver", "fleet_manager") and _s(user.ministry_id) != caller_ministry:
                return {"success": False, "errors": ["You can only deactivate users within your own ministry."]}

            setattr(user, "is_active", False)
            db.commit()
            name = str(user.name)
        finally:
            db.close()
    except Exception as exc:
        return {"success": False, "errors": [f"Database error: {exc}"]}

    logger.info(f"[HREngine] User {user_id} deactivated by {deactivated_by}")
    return {"success": True, "message": f"User '{name}' has been deactivated."}


def reactivate_user(user_id: str, reactivated_by: str) -> dict:
    caller_ministry = _get_caller_ministry(reactivated_by)

    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            user = db.query(DbUser).filter(DbUser.user_id == user_id).first()
            if not user:
                return {"success": False, "errors": [f"User '{user_id}' not found."]}
            if caller_ministry and _s(user.role) not in ("driver", "fleet_manager") and _s(user.ministry_id) != caller_ministry:
                return {"success": False, "errors": ["You can only reactivate users within your own ministry."]}

            setattr(user, "is_active", True)
            db.commit()
            name = str(user.name)
        finally:
            db.close()
    except Exception as exc:
        return {"success": False, "errors": [f"Database error: {exc}"]}

    logger.info(f"[HREngine] User {user_id} reactivated by {reactivated_by}")
    return {"success": True, "message": f"User '{name}' has been reactivated."}


# ===========================================================================
# PASSWORD RESET
# ===========================================================================

def reset_password(user_id: str, new_password: str, reset_by: str) -> dict:
    if len(new_password) < 6:
        return {"success": False, "errors": ["Password must be at least 6 characters."]}

    caller_ministry = _get_caller_ministry(reset_by)

    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            user = db.query(DbUser).filter(DbUser.user_id == user_id).first()
            if not user:
                return {"success": False, "errors": [f"User '{user_id}' not found."]}
            if _s(user.role) == "system_admin" and user_id != reset_by:
                return {"success": False, "errors": ["Cannot reset System Administrator password."]}
            if caller_ministry and _s(user.role) not in ("driver", "fleet_manager") and _s(user.ministry_id) != caller_ministry:
                return {"success": False, "errors": ["You can only reset passwords for users in your own ministry."]}

            setattr(user, "password_hash", _hash_password(new_password))
            db.commit()
            name = str(user.name)
        finally:
            db.close()
    except Exception as exc:
        return {"success": False, "errors": [f"Database error: {exc}"]}

    try:
        auth_users = _get_all_auth_users()
        au = next((u for u in auth_users if u.user_id == user_id), None)
        if au:
            au.password_hash = _hash_password(new_password)
    except Exception:
        pass

    logger.info(f"[HREngine] Password reset for {user_id} by {reset_by}")
    return {"success": True, "message": f"Password reset for '{name}'."}


# ===========================================================================
# STANDBY PROVIDER MANAGEMENT
# ===========================================================================

def create_standby_provider(data: dict, created_by: str) -> dict:
    errors = []
    if not data.get("name"):         errors.append("Provider / company name is required.")
    if not data.get("driver_name"):  errors.append("Driver name is required.")
    if not data.get("phone"):        errors.append("Phone number is required.")
    if not data.get("vehicle_type"): errors.append("Vehicle type is required.")
    if errors:
        return {"success": False, "errors": errors}

    from fleet_management.models import VehicleType
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS, StandbyProvider

    vtype = VehicleType.SEDAN
    try:
        vtype = VehicleType(data["vehicle_type"].lower())
    except ValueError:
        return {"success": False, "errors": [
            f"Invalid vehicle type '{data['vehicle_type']}'. "
            f"Valid types: {[v.value for v in VehicleType]}"
        ]}

    provider_id = f"SP{uuid4().hex[:6].upper()}"

    STANDBY_PROVIDERS.append(StandbyProvider(
        provider_id  = provider_id,
        name         = data["name"].strip(),
        driver_name  = data["driver_name"].strip(),
        phone_number = data["phone"].strip(),
        vehicle_type = vtype,
        capacity     = int(data.get("capacity", 4)),
        latitude     = float(data.get("latitude", -29.3167)),
        longitude    = float(data.get("longitude", 27.4833)),
    ))

    if data.get("email") and data.get("password"):
        login_result = create_user({
            "name":          data["driver_name"],
            "email":         data["email"],
            "password":      data["password"],
            "role":          "standby_provider",
            "provider_name": data["name"],
            "vehicle_type":  data["vehicle_type"],
            "capacity":      data.get("capacity", 4),
            "phone":         data["phone"],
            "latitude":      data.get("latitude", -29.3167),
            "longitude":     data.get("longitude", 27.4833),
        }, created_by=created_by)
        if not login_result.get("success"):
            logger.warning(f"[HREngine] Standby login account failed: {login_result['errors']}")

    logger.info(f"[HREngine] Standby provider {provider_id} ({data['name']}) registered by {created_by}")
    return {
        "success":      True,
        "provider_id":  provider_id,
        "name":         data["name"],
        "driver_name":  data["driver_name"],
        "vehicle_type": vtype.value,
        "message":      f"Standby provider '{data['name']}' registered successfully.",
    }


def list_standby_providers() -> list[dict]:
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS
    return [{
        "provider_id":       p.provider_id,
        "name":              p.name,
        "driver_name":       p.driver_name,
        "phone":             getattr(p, 'phone_number', None),
        "vehicle_type":      p.vehicle_type.value if hasattr(p.vehicle_type, 'value') else str(p.vehicle_type),
        "capacity":          p.capacity,
        "reliability_score": p.reliability_score,
        "is_available":      p.is_available,
        "current_trip_id":   p.current_trip_id,
        "trips_completed":   getattr(p, 'trips_completed', 0),
        "latitude":          p.latitude,
        "longitude":         p.longitude,
    } for p in STANDBY_PROVIDERS]


def update_standby_provider(provider_id: str, data: dict, updated_by: str) -> dict:
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS
    provider = next((p for p in STANDBY_PROVIDERS if p.provider_id == provider_id), None)
    if not provider:
        return {"success": False, "errors": [f"Provider '{provider_id}' not found."]}

    if data.get("name"):        provider.name         = data["name"].strip()
    if data.get("driver_name"): provider.driver_name  = data["driver_name"].strip()
    if data.get("phone"):       provider.phone_number = data["phone"].strip()
    if data.get("latitude"):    provider.latitude     = float(data["latitude"])
    if data.get("longitude"):   provider.longitude    = float(data["longitude"])
    if "is_available" in data:  provider.is_available = bool(data["is_available"])
    if data.get("vehicle_type"):
        from fleet_management.models import VehicleType
        try:
            provider.vehicle_type = VehicleType(data["vehicle_type"].lower())
        except ValueError:
            pass
    if data.get("capacity"):
        provider.capacity = int(data["capacity"])

    logger.info(f"[HREngine] Standby provider {provider_id} updated by {updated_by}")
    return {"success": True, "provider_id": provider_id, "message": f"Provider '{provider.name}' updated."}


def deactivate_standby_provider(provider_id: str, deactivated_by: str) -> dict:
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS
    provider = next((p for p in STANDBY_PROVIDERS if p.provider_id == provider_id), None)
    if not provider:
        return {"success": False, "errors": [f"Provider '{provider_id}' not found."]}

    provider.is_available = False
    logger.info(f"[HREngine] Standby provider {provider_id} deactivated by {deactivated_by}")
    return {"success": True, "message": f"Provider '{provider.name}' has been deactivated."}
