"""
hr_service/api/hr_api.py
-------------------------
FastAPI router for HR Employee user management.

All endpoints require x-user-id and x-user-role headers (set from JWT token payload).
HR employees are automatically scoped to their own ministry.
System admins can access system-wide views.
"""

from fastapi import APIRouter, HTTPException, Header, status
from pydantic import BaseModel
from typing import Optional

from hr_service.hr_engine import (
    list_ministry_users,
    list_all_users,
    create_user,
    edit_user,
    deactivate_user,
    reactivate_user,
    reset_password,
    create_standby_provider,
    list_standby_providers,
    update_standby_provider,
    deactivate_standby_provider,
)

router = APIRouter(prefix="/hr", tags=["HR Service"])


# ===========================================================================
# REQUEST MODELS
# ===========================================================================

class CreateUserRequest(BaseModel):
    name:           str
    email:          str
    password:       str
    role:           str                   # employee | hr_employee | admin_manager | driver | standby_provider
    ministry_id:    Optional[str]  = None
    category:       Optional[str]  = None # A / B / C for employees
    license_number: Optional[str]  = None # for drivers
    provider_name:  Optional[str]  = None # for standby providers
    vehicle_type:   Optional[str]  = None # for standby providers / drivers
    capacity:       Optional[int]  = 4
    phone:          Optional[str]  = None
    latitude:       Optional[float] = None
    longitude:      Optional[float] = None


class EditUserRequest(BaseModel):
    name:        Optional[str]  = None
    email:       Optional[str]  = None
    password:    Optional[str]  = None
    ministry_id: Optional[str]  = None
    category:    Optional[str]  = None
    is_active:   Optional[bool] = None


class ResetPasswordRequest(BaseModel):
    new_password: str


class CreateStandbyProviderRequest(BaseModel):
    name:         str             # company / provider name
    driver_name:  str
    phone:        str
    vehicle_type: str             # sedan | suv | 4x4 | minibus | truck
    capacity:     Optional[int]   = 4
    latitude:     Optional[float] = None
    longitude:    Optional[float] = None
    email:        Optional[str]   = None  # if provided, creates a login account
    password:     Optional[str]   = None  # required if email is provided


class EditStandbyProviderRequest(BaseModel):
    name:         Optional[str]   = None
    driver_name:  Optional[str]   = None
    phone:        Optional[str]   = None
    vehicle_type: Optional[str]   = None
    capacity:     Optional[int]   = None
    latitude:     Optional[float] = None
    longitude:    Optional[float] = None
    is_available: Optional[bool]  = None


# ===========================================================================
# AUTH HELPERS
# ===========================================================================

def _require_hr(x_user_id: Optional[str], x_user_role: Optional[str]) -> str:
    """Validates that the caller is an HR employee or system admin. Returns user_id."""
    if not x_user_id or x_user_role not in ("hr_employee", "system_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only HR employees can access user management.",
        )
    return x_user_id


def _require_any_staff(x_user_id: Optional[str], x_user_role: Optional[str]) -> str:
    """Any logged-in staff member can read their own ministry users."""
    allowed = ("hr_employee", "system_admin", "admin_manager", "fleet_manager")
    if not x_user_id or x_user_role not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions.",
        )
    return x_user_id


# ===========================================================================
# USER ENDPOINTS
# ===========================================================================

@router.get("/users", status_code=200, summary="List users (ministry-scoped for HR, system-wide for admin)")
def get_users(
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_any_staff(x_user_id, x_user_role)
    if x_user_role == "system_admin":
        users = list_all_users()
    else:
        users = list_ministry_users(caller)
    return {"users": users, "total": len(users)}


@router.post("/users", status_code=201, summary="Create a new user (employee, HR, admin, driver, standby)")
def add_user(
    data: CreateUserRequest,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    result = create_user(data.model_dump(), created_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.patch("/users/{user_id}", status_code=200, summary="Edit an employee's details")
def update_user(
    user_id: str,
    data: EditUserRequest,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    result = edit_user(user_id, data.model_dump(exclude_none=True), edited_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.post("/users/{user_id}/deactivate", status_code=200, summary="Deactivate a user (soft delete)")
def deactivate(
    user_id: str,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    result = deactivate_user(user_id, deactivated_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.post("/users/{user_id}/reactivate", status_code=200, summary="Reactivate a deactivated user")
def reactivate(
    user_id: str,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    result = reactivate_user(user_id, reactivated_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.post("/users/{user_id}/reset-password", status_code=200, summary="Reset a user's password")
def reset_pwd(
    user_id: str,
    data: ResetPasswordRequest,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    result = reset_password(user_id, data.new_password, reset_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.delete("/users/{user_id}", status_code=200, summary="Delete (deactivate) a user — alias for /deactivate")
def delete_user(
    user_id: str,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    result = deactivate_user(user_id, deactivated_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


# ===========================================================================
# STANDBY PROVIDER ENDPOINTS
# ===========================================================================

@router.get("/standby-providers", status_code=200, summary="List all standby (private) vehicle providers")
def get_standby_providers(
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    _require_any_staff(x_user_id, x_user_role)
    providers = list_standby_providers()
    return {"providers": providers, "total": len(providers)}


@router.post("/standby-providers", status_code=201, summary="Register a new standby provider")
def add_standby_provider(
    data: CreateStandbyProviderRequest,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    if data.email and not data.password:
        raise HTTPException(status_code=400, detail="Password is required when email is provided.")
    result = create_standby_provider(data.model_dump(), created_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.patch("/standby-providers/{provider_id}", status_code=200, summary="Update a standby provider's details")
def update_provider(
    provider_id: str,
    data: EditStandbyProviderRequest,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    result = update_standby_provider(provider_id, data.model_dump(exclude_none=True), updated_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.post("/standby-providers/{provider_id}/deactivate", status_code=200, summary="Deactivate a standby provider")
def deactivate_provider(
    provider_id: str,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    result = deactivate_standby_provider(provider_id, deactivated_by=caller)
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["errors"])
    return result


@router.post("/standby-providers/{provider_id}/reactivate", status_code=200, summary="Reactivate a standby provider")
def reactivate_provider(
    provider_id: str,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    caller = _require_hr(x_user_id, x_user_role)
    from fleet_management.engines.standby_market_engine import STANDBY_PROVIDERS
    provider = next((p for p in STANDBY_PROVIDERS if p.provider_id == provider_id), None)
    if not provider:
        raise HTTPException(status_code=404, detail=f"Provider '{provider_id}' not found.")
    provider.is_available = True
    return {"success": True, "message": f"Provider '{provider.name}' reactivated."}


# ===========================================================================
# MINISTRY SUMMARY
# ===========================================================================

@router.get("/ministry/{ministry_id}/summary", status_code=200, summary="Get employee count and role breakdown for a ministry")
def ministry_summary(
    ministry_id: str,
    x_user_id:   Optional[str] = Header(None),
    x_user_role: Optional[str] = Header(None),
):
    _require_any_staff(x_user_id, x_user_role)
    try:
        from database.schema import SessionLocal, User as DbUser
        from sqlalchemy import func
        db = SessionLocal()
        try:
            rows = db.query(DbUser.role, func.count(DbUser.user_id))\
                     .filter(DbUser.ministry_id == ministry_id)\
                     .group_by(DbUser.role).all()
            role_counts = {role: count for role, count in rows}
            total = db.query(DbUser).filter(DbUser.ministry_id == ministry_id).count()
            active = db.query(DbUser).filter(
                DbUser.ministry_id == ministry_id, DbUser.is_active == True
            ).count()
        finally:
            db.close()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    return {
        "ministry_id":  ministry_id,
        "total_users":  total,
        "active_users": active,
        "by_role":      role_counts,
    }
