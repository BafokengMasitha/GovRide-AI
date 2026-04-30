import os, hmac, hashlib, base64, json, logging
from datetime import datetime, timedelta
from typing import Optional
from fleet_management.models import UserRole

log = logging.getLogger("govride.auth")

SECRET_KEY = os.getenv("GOVRIDE_SECRET_KEY", "govride-ai-lesotho-fleet-secret-2025")
TOKEN_EXPIRY_HOURS = 24

class AuthUser:
    def __init__(self, user_id, name, email, password_hash, role, ministry_id=None, driver_id=None, provider_id=None, category=None):
        self.user_id = user_id; self.name = name; self.email = email
        self.password_hash = password_hash; self.role = role
        self.ministry_id = ministry_id; self.driver_id = driver_id; self.provider_id = provider_id; self.category = category; self.is_active = True

def _hash_password(p): return hashlib.sha256(p.encode()).hexdigest()

# Hardcoded fallback users (used only when DB lookup fails or for special roles)
AUTH_USERS = [
    AuthUser("SP001","Mpho Letsie",   "mpho@standby.ls",  _hash_password("provider123"), UserRole.STANDBY_PROVIDER, provider_id="SP001"),
    AuthUser("SP002","Nthabi Mokoena","nthabi@standby.ls", _hash_password("provider123"), UserRole.STANDBY_PROVIDER, provider_id="SP002"),
]

# Map DB role strings → UserRole enum
_ROLE_MAP = {
    "employee":      UserRole.EMPLOYEE,
    "admin_manager": UserRole.ADMIN_MANAGER,
    "fleet_manager": UserRole.FLEET_MANAGER,
    "driver":        UserRole.DRIVER,
    "hr_employee":   UserRole.HR_EMPLOYEE,
    "standby_provider": UserRole.STANDBY_PROVIDER,
    "director": UserRole.DIRECTOR,
}

def _get_db_user(email: str):
    """Query the users table by email. Returns the ORM row or None."""
    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            return db.query(DbUser).filter(DbUser.email.ilike(email.strip())).first()
        finally:
            db.close()
    except Exception as exc:
        log.warning(f"[Auth] DB lookup failed for {email!r}: {exc}")
        return None

def _b64url_encode(data): return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
def _b64url_decode(s):
    padding = 4 - len(s) % 4
    if padding != 4: s += "=" * padding
    return base64.urlsafe_b64decode(s)

def _create_token(payload):
    header = _b64url_encode(json.dumps({"alg":"HS256","typ":"JWT"}).encode())
    body   = _b64url_encode(json.dumps(payload).encode())
    msg    = f"{header}.{body}".encode()
    sig    = hmac.new(SECRET_KEY.encode(), msg, hashlib.sha256).digest()
    return f"{header}.{body}.{_b64url_encode(sig)}"

def _verify_token(token):
    try:
        parts = token.split(".")
        if len(parts) != 3: return None
        header, body, sig = parts
        msg = f"{header}.{body}".encode()
        expected = hmac.new(SECRET_KEY.encode(), msg, hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url_encode(expected), sig): return None
        payload = json.loads(_b64url_decode(body))
        if payload.get("exp") and datetime.utcnow().timestamp() > payload["exp"]: return None
        return payload
    except: return None

def _build_token_response(user_id, name, email, role_value, ministry_id,
                           driver_id, provider_id, category):
    exp = datetime.utcnow() + timedelta(hours=TOKEN_EXPIRY_HOURS)
    payload = {
        "sub": user_id, "name": name, "email": email,
        "role": role_value, "ministry_id": ministry_id,
        "driver_id": driver_id, "provider_id": provider_id,
        "category": category,
        "exp": exp.timestamp(), "iat": datetime.utcnow().timestamp(),
    }
    return {
        "success": True,
        "access_token": _create_token(payload),
        "token_type": "bearer",
        "expires_in": TOKEN_EXPIRY_HOURS * 3600,
        "user": {
            "user_id": user_id, "name": name, "email": email,
            "role": role_value, "ministry_id": ministry_id,
            "driver_id": driver_id, "provider_id": provider_id,
            "category": category,
        },
    }

def login(email, password):
    pw_hash = _hash_password(password)

    # ── 1. Try the populated DB ────────────────────────────────
    db_user = _get_db_user(email)
    if db_user:
        if not db_user.is_active:
            return {"success": False, "errors": ["Account disabled."]}
        if db_user.password_hash != pw_hash:
            return {"success": False, "errors": ["Invalid email or password."]}
        role      = _ROLE_MAP.get(db_user.role, UserRole.EMPLOYEE)
        category  = db_user.priority_tier   # "A", "B", "C" or None
        driver_id = db_user.driver_id       # set for drivers in the DB
        provider_id = db_user.user_id if db_user.role == "standby_provider" else None
        return _build_token_response(
            db_user.user_id, db_user.name, db_user.email,
            role.value, db_user.ministry_id, driver_id, provider_id, category,
        )

    # ── 2. Fall back to hardcoded special-role users ───────────
    user = next((u for u in AUTH_USERS if u.email.lower() == email.lower()), None)
    if not user:
        return {"success": False, "errors": ["Invalid email or password."]}
    if not user.is_active:
        return {"success": False, "errors": ["Account disabled."]}
    if user.password_hash != pw_hash:
        return {"success": False, "errors": ["Invalid email or password."]}
    return _build_token_response(
        user.user_id, user.name, user.email,
        user.role.value, user.ministry_id, user.driver_id, user.provider_id, user.category,
    )

def verify_token(token): return _verify_token(token)
def get_current_user(token): return _verify_token(token)

def get_user_by_id(user_id):
    """Return an AuthUser-compatible object by user_id (checks DB first)."""
    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            u = db.query(DbUser).filter(DbUser.user_id == user_id).first()
            if u:
                role = _ROLE_MAP.get(u.role, UserRole.EMPLOYEE)
                au = AuthUser(u.user_id, u.name, u.email, u.password_hash, role,
                              ministry_id=u.ministry_id, driver_id=u.driver_id,
                              category=u.priority_tier)
                au.is_active = bool(u.is_active)
                return au
        finally:
            db.close()
    except Exception:
        pass
    return next((u for u in AUTH_USERS if u.user_id == user_id), None)

def list_users():
    """Return all users from DB (plus fallback list)."""
    rows = []
    try:
        from database.schema import SessionLocal, User as DbUser
        db = SessionLocal()
        try:
            db_users = db.query(DbUser).all()
            rows = [{"user_id": u.user_id, "name": u.name, "email": u.email,
                     "role": u.role, "ministry_id": u.ministry_id,
                     "is_active": bool(u.is_active)} for u in db_users]
        finally:
            db.close()
    except Exception:
        pass
    if not rows:
        rows = [{"user_id": u.user_id, "name": u.name, "email": u.email,
                 "role": u.role.value, "ministry_id": u.ministry_id, "is_active": u.is_active}
                for u in AUTH_USERS]
    return rows
