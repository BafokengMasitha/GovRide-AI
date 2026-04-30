"""
hr_service/hr_engine.py
------------------------
Responsible for user management across all roles.

HR Employee can:
  - List all users in the system
  - Add new users (all roles except system_admin)
  - Edit existing users (name, email, category, ministry, status)
  - Deactivate / reactivate users (soft delete)

Rules:
  - HR cannot edit or deactivate system administrators
  - HR cannot change their own role
  - Creating a DRIVER also adds them to the DRIVER_POOL
  - Creating a STANDBY_PROVIDER also adds them to STANDBY_PROVIDERS
  - Creating an EMPLOYEE/HR_EMPLOYEE sets priority from category
  - Passwords are hashed before storage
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
# HELPERS
# ===========================================================================

def _hash_password(password: str) -> str:
    return hmac.new(b"govride-secret-key", password.encode(), hashlib.sha256).hexdigest()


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
    return f"{prefix}{uuid4().hex[:4].upper()}"


def _get_all_auth_users():
    """
    Returns all users from the DB (via auth_service.list_users),
    wrapping each row in an AuthUser-compatible object so the rest of
    hr_engine can use .role, .user_id, .email, etc.
    """
    from auth.auth_service import AuthUser, list_users, _ROLE_MAP, AUTH_USERS
    from fleet_management.models import UserRole
    rows = list_users()
    if not rows:
        return AUTH_USERS
    result = []
    for r in rows:
        role_val = r.get("role", "employee")
        role = _ROLE_MAP.get(role_val, UserRole.EMPLOYEE)
        au = AuthUser(
            user_id=r["user_id"], name=r["name"], email=r["email"],
            password_hash="", role=role,
            ministry_id=r.get("ministry_id"),
            driver_id=r.get("driver_id"),
            provider_id=r.get("provider_id"),
            category=r.get("category"),
        )
        au.is_active = bool(r.get("is_active", True))
        result.append(au)
    return result


def _get_auth_user_class():
    from auth.auth_service import AuthUser
    return AuthUser


# ===========================================================================
# LIST
# ===========================================================================

def list_all_users() -> list[dict]:
    """
    Returns all users across all roles.
    Combines auth users with fleet data for a unified view.
    """
    from fleet_management.engines.trip_request_processor import EMPLOYEES
    from fleet_management.engines.heuristic_allocation_engine import (
        ADMIN_MANAGERS, FLEET_MANAGERS, DRIVER_POOL
    )
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS

    auth_users = _get_all_auth_users()

    result = []
    for u in auth_users:
        # Get extra data based on role
        extra = {}
        if u.role == UserRole.DRIVER:
            lookup_id = u.driver_id or u.user_id   # DB users have driver_id set
            driver = next((d for d in DRIVER_POOL if d.driver_id == lookup_id), None)
            if driver:
                extra = {
                    "license_number":          driver.license_number,
                    "hours_driven_this_period": driver.hours_driven_this_period,
                    "driver_status":           driver.status.value,
                }
        elif u.role == UserRole.STANDBY_PROVIDER:
            provider = next((p for p in STANDBY_PROVIDERS if p.provider_id == u.provider_id), None)
            if provider:
                extra = {
                    "provider_name":       provider.name,
                    "vehicle_type":        provider.vehicle_type.value if hasattr(provider.vehicle_type, 'value') else str(provider.vehicle_type),
                    "reliability_score":   provider.reliability_score,
                    "is_available":        provider.is_available,
                }

        result.append({
            "user_id":     u.user_id,
            "name":        u.name,
            "email":       u.email,
            "role":        u.role.value,
            "ministry_id": u.ministry_id,
            "category":    u.category,
            "driver_id":   u.driver_id,
            "provider_id": u.provider_id,
            "is_active":   u.is_active,
            **extra,
        })

    return result


# ===========================================================================
# CREATE
# ===========================================================================

def create_user(data: dict, created_by: str) -> dict:
    """
    Creates a new user across auth, fleet, and relevant pools.

    data fields:
      name, email, password, role, ministry_id (optional),
      category (A/B/C — for employees), license_number (for drivers),
      provider_name, vehicle_type, phone (for standby providers)
    """
    errors = []

    # Validate required fields
    if not data.get("name"):
        errors.append("Name is required.")
    if not data.get("email"):
        errors.append("Email is required.")
    if not data.get("password"):
        errors.append("Password is required.")
    if not data.get("role"):
        errors.append("Role is required.")

    if errors:
        return {"success": False, "errors": errors}

    # Validate role
    try:
        role = UserRole(data["role"])
    except ValueError:
        return {"success": False, "errors": [f"Invalid role: {data['role']}"]}

    # HR cannot create system admins
    if role == UserRole.SYSTEM_ADMIN:
        return {"success": False, "errors": ["HR cannot create System Administrator accounts."]}

    # Check email uniqueness
    auth_users = _get_all_auth_users()
    if any(u.email.lower() == data["email"].lower() for u in auth_users):
        return {"success": False, "errors": [f"Email '{data['email']}' is already registered."]}

    # Generate user ID
    user_id = _generate_user_id(role)

    # Category for employees
    category = None
    if role in (UserRole.EMPLOYEE, UserRole.HR_EMPLOYEE):
        cat_val = data.get("category", "C")
        try:
            category = EmployeeCategory(cat_val).value
        except ValueError:
            category = "C"

    # Create auth user
    AuthUser = _get_auth_user_class()
    driver_id   = user_id if role == UserRole.DRIVER else None
    provider_id = user_id if role == UserRole.STANDBY_PROVIDER else None

    new_auth_user = AuthUser(
        user_id       = user_id,
        name          = data["name"].strip(),
        email         = data["email"].strip().lower(),
        password_hash = _hash_password(data["password"]),
        role          = role,
        ministry_id   = data.get("ministry_id"),
        driver_id     = driver_id,
        provider_id   = provider_id,
        category      = category,
    )
    auth_users.append(new_auth_user)

    # Add to fleet pool based on role
    _add_to_fleet_pool(user_id, role, data, category)

    logger.info(
        f"[HREngine] User {user_id} ({data['name']}) "
        f"created as {role.value} by {created_by}"
    )

    return {
        "success": True,
        "user_id": user_id,
        "name":    data["name"],
        "role":    role.value,
        "message": f"User '{data['name']}' created successfully as {role.value.replace('_', ' ').title()}.",
    }


def _add_to_fleet_pool(user_id: str, role: UserRole, data: dict, category: Optional[str]) -> None:
    """Adds the new user to the appropriate fleet pool."""

    if role == UserRole.EMPLOYEE or role == UserRole.HR_EMPLOYEE:
        from fleet_management.engines.trip_request_processor import EMPLOYEES
        from fleet_management.models import EmployeeCategory as EC
        EMPLOYEES.append(User(
            user_id     = user_id,
            name        = data["name"].strip(),
            role        = role,
            ministry_id = data.get("ministry_id"),
            category    = EC(category) if category else None,
        ))

    elif role == UserRole.ADMIN_MANAGER:
        from fleet_management.engines.heuristic_allocation_engine import ADMIN_MANAGERS
        ADMIN_MANAGERS.append(User(
            user_id     = user_id,
            name        = data["name"].strip(),
            role        = role,
            ministry_id = data.get("ministry_id"),
        ))

    elif role == UserRole.FLEET_MANAGER:
        from fleet_management.engines.heuristic_allocation_engine import FLEET_MANAGERS
        FLEET_MANAGERS.append(User(
            user_id = user_id,
            name    = data["name"].strip(),
            role    = role,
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
        from fleet_management.engines.standby_market_engine import (
            STANDBY_PROVIDERS, StandbyProvider
        )
        from fleet_management.models import VehicleType
        vtype = VehicleType.SEDAN
        try:
            vtype = VehicleType(data.get("vehicle_type", "sedan").lower())
        except ValueError:
            pass

        STANDBY_PROVIDERS.append(StandbyProvider(
            provider_id   = user_id,
            name          = data.get("provider_name", data["name"]).strip(),
            driver_name   = data["name"].strip(),
            phone_number  = data.get("phone", ""),
            vehicle_type  = vtype,
            capacity      = int(data.get("capacity", 4)),
            latitude      = float(data.get("latitude", -29.3167)),
            longitude     = float(data.get("longitude", 27.4833)),
        ))


# ===========================================================================
# EDIT
# ===========================================================================

def edit_user(user_id: str, data: dict, edited_by: str) -> dict:
    """
    Updates an existing user's details.
    Editable: name, email, ministry_id, category, is_active.
    Not editable: role, password (use reset), user_id.
    """
    auth_users = _get_all_auth_users()
    user = next((u for u in auth_users if u.user_id == user_id), None)

    if not user:
        return {"success": False, "errors": [f"User '{user_id}' not found."]}

    # HR cannot edit system admins
    if user.role == UserRole.SYSTEM_ADMIN:
        return {"success": False, "errors": ["System Administrator accounts cannot be edited by HR."]}

    # HR cannot change their own role
    if user_id == edited_by and data.get("role") and data["role"] != user.role.value:
        return {"success": False, "errors": ["You cannot change your own role."]}

    # Check email uniqueness if changing
    if data.get("email") and data["email"].lower() != user.email.lower():
        if any(u.email.lower() == data["email"].lower() for u in auth_users if u.user_id != user_id):
            return {"success": False, "errors": [f"Email '{data['email']}' is already in use."]}

    # Apply updates to auth user
    if data.get("name"):
        user.name = data["name"].strip()
    if data.get("email"):
        user.email = data["email"].strip().lower()
    if data.get("ministry_id") is not None:
        user.ministry_id = data["ministry_id"]
    if data.get("category") and user.role in (UserRole.EMPLOYEE, UserRole.HR_EMPLOYEE):
        try:
            user.category = EmployeeCategory(data["category"]).value
        except ValueError:
            pass
    if data.get("password"):
        user.password_hash = _hash_password(data["password"])
    if "is_active" in data:
        user.is_active = bool(data["is_active"])

    # Sync name change to fleet pools
    _sync_name_to_pool(user_id, user.role, user.name)

    logger.info(f"[HREngine] User {user_id} updated by {edited_by}")

    return {
        "success": True,
        "user_id": user_id,
        "message": f"User '{user.name}' updated successfully.",
    }


def _sync_name_to_pool(user_id: str, role: UserRole, new_name: str) -> None:
    """Keeps fleet pool names in sync with auth user name changes."""
    try:
        if role in (UserRole.EMPLOYEE, UserRole.HR_EMPLOYEE):
            from fleet_management.engines.trip_request_processor import EMPLOYEES
            emp = next((e for e in EMPLOYEES if e.user_id == user_id), None)
            if emp:
                emp.name = new_name
        elif role == UserRole.DRIVER:
            from fleet_management.engines.heuristic_allocation_engine import DRIVER_POOL
            drv = next((d for d in DRIVER_POOL if d.driver_id == user_id), None)
            if drv:
                drv.name = new_name
        elif role == UserRole.ADMIN_MANAGER:
            from fleet_management.engines.heuristic_allocation_engine import ADMIN_MANAGERS
            adm = next((a for a in ADMIN_MANAGERS if a.user_id == user_id), None)
            if adm:
                adm.name = new_name
    except Exception as e:
        logger.warning(f"[HREngine] Pool sync failed for {user_id}: {e}")


# ===========================================================================
# DEACTIVATE / REACTIVATE
# ===========================================================================

def deactivate_user(user_id: str, deactivated_by: str) -> dict:
    """Soft-deactivates a user. They cannot log in but history is preserved."""
    auth_users = _get_all_auth_users()
    user = next((u for u in auth_users if u.user_id == user_id), None)

    if not user:
        return {"success": False, "errors": [f"User '{user_id}' not found."]}
    if user.role == UserRole.SYSTEM_ADMIN:
        return {"success": False, "errors": ["System Administrator accounts cannot be deactivated."]}
    if user_id == deactivated_by:
        return {"success": False, "errors": ["You cannot deactivate your own account."]}

    user.is_active = False
    logger.info(f"[HREngine] User {user_id} deactivated by {deactivated_by}")
    return {"success": True, "message": f"User '{user.name}' has been deactivated."}


def reactivate_user(user_id: str, reactivated_by: str) -> dict:
    """Reactivates a previously deactivated user."""
    auth_users = _get_all_auth_users()
    user = next((u for u in auth_users if u.user_id == user_id), None)

    if not user:
        return {"success": False, "errors": [f"User '{user_id}' not found."]}

    user.is_active = True
    logger.info(f"[HREngine] User {user_id} reactivated by {reactivated_by}")
    return {"success": True, "message": f"User '{user.name}' has been reactivated."}


def reset_password(user_id: str, new_password: str, reset_by: str) -> dict:
    """Resets a user's password."""
    auth_users = _get_all_auth_users()
    user = next((u for u in auth_users if u.user_id == user_id), None)

    if not user:
        return {"success": False, "errors": [f"User '{user_id}' not found."]}
    if user.role == UserRole.SYSTEM_ADMIN and user_id != reset_by:
        return {"success": False, "errors": ["Cannot reset System Administrator password."]}
    if len(new_password) < 6:
        return {"success": False, "errors": ["Password must be at least 6 characters."]}

    user.password_hash = _hash_password(new_password)
    logger.info(f"[HREngine] Password reset for {user_id} by {reset_by}")
    return {"success": True, "message": f"Password reset for '{user.name}'."}