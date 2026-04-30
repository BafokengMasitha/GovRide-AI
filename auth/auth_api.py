"""auth/auth_api.py — Authentication endpoints."""
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel
from typing import Optional
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'services'))
from auth.auth_service import login, verify_token, list_users, get_user_by_id

router = APIRouter(prefix="/auth", tags=["Authentication"])

class LoginIn(BaseModel):
    email: str
    password: str

class TokenVerifyIn(BaseModel):
    token: str

@router.post("/login", summary="Login and receive JWT token")
def do_login(data: LoginIn):
    result = login(data.email, data.password)
    if not result["success"]:
        raise HTTPException(status_code=401, detail=result["errors"][0])
    return result

@router.post("/verify", summary="Verify a JWT token")
def do_verify(data: TokenVerifyIn):
    payload = verify_token(data.token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    return {"valid": True, "user": payload}

@router.get("/me", summary="Get current user from Authorization header")
def me(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header.")
    token = authorization.replace("Bearer ", "")
    payload = verify_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")
    return payload

@router.get("/users", summary="List all users (Fleet Manager only)")
def users():
    return {"users": list_users()}

@router.get("/demo-credentials", summary="Demo login credentials organised by ministry")
def demo_creds():
    """
    Quick-start demo credentials for all roles.
    All passwords: demo123

    Structure:
      - 3 ministries × (3 employees + 1 admin manager + 1 HR employee)
      - 1 fleet manager (system-wide)
      - 4 drivers
      - 4 standby providers
    """
    return {
        "note": "All demo passwords: demo123",
        "ministries": [
            {
                "ministry_id":   "MIN001",
                "ministry_name": "Ministry of Defence and National Security",
                "users": [
                    {"role": "employee",      "email": "thabo@min001.gov.ls",     "name": "Thabo Nkhahle"},
                    {"role": "employee",      "email": "palesa@min001.gov.ls",    "name": "Palesa Mokete"},
                    {"role": "employee",      "email": "lebohang@min001.gov.ls",  "name": "Lebohang Ts'ita"},
                    {"role": "admin_manager", "email": "mpho@min001.gov.ls",      "name": "Mpho Mofokeng"},
                    {"role": "hr_employee",   "email": "nthabi.hr@min001.gov.ls", "name": "Nthabi Sefali"},
                ],
            },
            {
                "ministry_id":   "MIN002",
                "ministry_name": "Ministry of Health",
                "users": [
                    {"role": "employee",      "email": "tshepo@min002.gov.ls",    "name": "Tshepo Khiba"},
                    {"role": "employee",      "email": "mamello@min002.gov.ls",   "name": "Mamello Ramotsete"},
                    {"role": "employee",      "email": "lineo@min002.gov.ls",     "name": "Lineo Mokhele"},
                    {"role": "admin_manager", "email": "lerato@min002.gov.ls",    "name": "Lerato Tšolo"},
                    {"role": "hr_employee",   "email": "sello.hr@min002.gov.ls",  "name": "Sello Molapo"},
                ],
            },
            {
                "ministry_id":   "MIN003",
                "ministry_name": "Ministry of Education and Training",
                "users": [
                    {"role": "employee",      "email": "motlatsi@min003.gov.ls",  "name": "Motlatsi Letuka"},
                    {"role": "employee",      "email": "maneo@min003.gov.ls",     "name": "Maneo Phafoli"},
                    {"role": "employee",      "email": "tseliso@min003.gov.ls",   "name": "Tšeliso Ntšekhe"},
                    {"role": "admin_manager", "email": "boitumelo@min003.gov.ls", "name": "Boitumelo Molefe"},
                    {"role": "hr_employee",   "email": "refiloe.hr@min003.gov.ls","name": "Refiloe Letsie"},
                ],
            },
        ],
        "system_wide": {
            "fleet_manager": [
                {"role": "fleet_manager", "email": "masechaba@fleet.gov.ls", "name": "Masechaba Ntlhoko"},
            ],
            "drivers": [
                {"role": "driver", "email": "motsamai.d@fleet.gov.ls",  "name": "Motsamai Sefuthi"},
                {"role": "driver", "email": "rethabile.d@fleet.gov.ls", "name": "Rethabile Moea"},
                {"role": "driver", "email": "kabelo.d@fleet.gov.ls",    "name": "Kabelo Ntaote"},
                {"role": "driver", "email": "ntsoaki.d@fleet.gov.ls",   "name": "Ntsoaki Makara"},
            ],
            "standby_providers": [
                {"role": "standby_provider", "email": "teboho.sp@private.ls",    "name": "Teboho Letsie",    "vehicle_type": "sedan"},
                {"role": "standby_provider", "email": "matsepho.sp@private.ls",  "name": "Matsepho Mokoena","vehicle_type": "suv"},
                {"role": "standby_provider", "email": "nkopane.sp@private.ls",   "name": "Nkopane Ramoeli", "vehicle_type": "4x4"},
                {"role": "standby_provider", "email": "limakatso.sp@private.ls", "name": "Limakatso Theko", "vehicle_type": "minibus"},
            ],
        },
    }
