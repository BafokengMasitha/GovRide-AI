"""
database/seed_csv_data.py
--------------------------
Seeds the static reference tables from the *small* Lesotho seed set
(rolled out 2026-04-26 to replace the multi-megabyte historical seed
that was causing dashboard lag).

What gets seeded from CSV (deterministic, idempotent):
  ministries.csv          → ministries
  parking_lots.csv        → parking_lots
  vehicles.csv            → vehicles
  drivers.csv             → drivers   (5-per-district active rule applied)
  users.csv               → users     (incl. position_title + email login)

What does NOT get seeded:
  trip_requests, billing_records, maintenance_tasks/records,
  notification_logs, trip_reports, ministry_budgets (other than a
  default placeholder per ministry).

  Operational tables stay empty until the system is exercised — this
  is the fix for the lag the user reported. The previous bundle pre-
  populated 30k+ trip rows, 1M+ notification rows and similar volumes
  of billing rows, all of which had to be loaded and joined on every
  dashboard refresh.

Insertion order respects FK dependencies:
  parking_lots → ministries → ministry_budgets
              → vehicles    (FK parking_lot_id)
              → drivers     (FK parking_lot_id, current_vehicle_id)
              → users       (FK ministry_id)
"""

import os
import logging
import hashlib
from datetime import datetime
from pathlib import Path
from collections import defaultdict

import pandas as pd
from sqlalchemy.orm import Session

from database.schema import (
    Ministry, MinistryBudget, ParkingLot,
    Driver, Vehicle, User,
)

log = logging.getLogger("govride.seed")


# ── Demo password — every seeded user can log in with this. ──────────────────
# The same hash is used by seed_demo_users.py so the login page demo buttons
# "just work" against any seeded account.
DEMO_PASSWORD = "demo123"
DEMO_PASSWORD_HASH = hashlib.sha256(DEMO_PASSWORD.encode()).hexdigest()


# ── Locate CSV directory ──────────────────────────────────────────────────────
_HERE = Path(__file__).parent
_CANDIDATES = [
    _HERE.parent / "seed_data",   # backend_new/seed_data  (canonical location)
    _HERE / "seed_data",
    Path(os.getenv("SEED_DATA_DIR", "/app/seed_data")),
]


def _csv_dir() -> Path:
    for p in _CANDIDATES:
        if p.exists():
            return p
    raise FileNotFoundError(
        f"Seed CSV directory not found. Checked: {_CANDIDATES}. "
        "Set SEED_DATA_DIR env var to override."
    )


def _read(filename: str, **kwargs) -> pd.DataFrame:
    path = _csv_dir() / filename
    df = pd.read_csv(path, **kwargs)
    log.info(f"  Loaded {filename}: {len(df)} rows")
    return df


def _parse_dt(val):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    if isinstance(val, datetime):
        return val
    try:
        return pd.to_datetime(val).to_pydatetime()
    except Exception:
        return None


# ── Ministry tier mapping ─────────────────────────────────────────────────────
_TIER_MAP = {
    "Ministry of Public Service":           ("administrative", 0.9),
    "Ministry of Education and Training":   ("high",           1.3),
    "Ministry of Local Government":         ("standard",       1.0),
    # Forward-compat for ministries that may appear in larger sets later
    "Ministry of Defence and National Security":       ("critical", 1.5),
    "Ministry of Health":                              ("critical", 1.5),
    "Ministry of Finance and Development Planning":    ("critical", 1.4),
    "Office of the Prime Minister":                    ("critical", 1.5),
}


def _ministry_tier(name: str):
    for key, (tier, mult) in _TIER_MAP.items():
        if key.lower() in name.lower():
            return tier, mult
    return "standard", 1.0


# ── 1. Ministries ─────────────────────────────────────────────────────────────
def seed_ministries(db: Session):
    df = _read("ministries.csv")
    rows = []
    for _, r in df.iterrows():
        name = str(r["ministry_name"])
        tier, mult = _ministry_tier(name)
        rows.append(Ministry(
            ministry_id=str(r["ministry_id"]),
            name=name,
            tier=tier,
            priority_multiplier=mult,
            is_active=True,
        ))
    db.bulk_save_objects(rows)
    db.flush()
    log.info(f"  ✓ ministries: {len(rows)}")


# ── 2. Default ministry budget — one per ministry for the current FY ─────────
def seed_ministry_budgets(db: Session):
    """One default M5,000,000 budget row per ministry so the budget UI
    has something to show. The admin can overwrite via the dashboard."""
    fy_start = datetime(datetime.now().year, 4, 1)
    fy_end   = datetime(datetime.now().year + 1, 3, 31, 23, 59, 59)
    fy_label = f"{fy_start.year}/{str(fy_end.year)[-2:]}"

    rows = []
    for m in db.query(Ministry).all():
        rows.append(MinistryBudget(
            ministry_id  = m.ministry_id,
            period_label = fy_label,
            period_start = fy_start,
            period_end   = fy_end,
            budget_lsl   = 5_000_000.0,
            spent_lsl    = 0.0,
            notes        = "Default seed-time budget. Edit via the Admin dashboard.",
        ))
    db.bulk_save_objects(rows)
    db.flush()
    log.info(f"  ✓ ministry_budgets (default): {len(rows)}")


# ── 3. Parking lots (one per district) ────────────────────────────────────────
def seed_parking_lots(db: Session):
    df = _read("parking_lots.csv")
    rows = []
    for _, r in df.iterrows():
        terrain = str(r.get("terrain_profile", "urban")).lower()
        if terrain not in ("urban", "flat", "hilly", "mountainous"):
            terrain = "urban"
        rows.append(ParkingLot(
            parking_lot_id   = str(r["parking_lot_id"]),
            parking_lot_name = str(r["parking_lot_name"]),
            district         = str(r["district"]),
            capital          = str(r["capital"]) if pd.notna(r.get("capital")) else None,
            capacity         = int(r["capacity"]) if pd.notna(r.get("capacity")) else 25,
            terrain_profile  = terrain,
            latitude         = float(r["latitude"])  if pd.notna(r.get("latitude"))  else None,
            longitude        = float(r["longitude"]) if pd.notna(r.get("longitude")) else None,
            status           = str(r.get("status", "active")).lower(),
        ))
    db.bulk_save_objects(rows)
    db.flush()
    log.info(f"  ✓ parking_lots: {len(rows)}")


# ── 4. Vehicles ───────────────────────────────────────────────────────────────
def seed_vehicles(db: Session):
    df = _read("vehicles.csv")
    rows = []
    for _, r in df.iterrows():
        vtype = str(r["vehicle_type"]).lower()
        if vtype not in ("sedan", "suv", "4x4", "minibus", "truck"):
            vtype = "sedan"
        ftype = str(r.get("fuel_type", "petrol")).lower()
        if ftype not in ("petrol", "diesel", "hybrid", "electric"):
            ftype = "petrol"
        status = str(r.get("current_status", "available")).lower()
        if status not in ("available", "on_trip", "maintenance"):
            status = "available"
        rows.append(Vehicle(
            vehicle_id               = str(r["vehicle_id"]),
            registration_number      = str(r["registration_number"]),
            vehicle_type             = vtype,
            fuel_type                = ftype,
            capacity                 = int(r["capacity"]) if pd.notna(r.get("capacity")) else 4,
            current_status           = status,
            readiness_score          = float(r["readiness_score"]) if pd.notna(r.get("readiness_score")) else 1.0,
            odometer_km              = float(r["odometer_km"]) if pd.notna(r.get("odometer_km")) else 0.0,
            last_service_odometer_km = float(r["last_service_odometer_km"]) if pd.notna(r.get("last_service_odometer_km")) else 0.0,
            manufacture_date         = _parse_dt(r.get("manufacture_date")),
            last_service_date        = _parse_dt(r.get("last_service_date")),
            location                 = str(r["location"]) if pd.notna(r.get("location")) else None,
            district                 = str(r["district"]) if pd.notna(r.get("district")) else None,
            parking_lot_id           = str(r["parking_lot_id"]) if pd.notna(r.get("parking_lot_id")) else None,
            current_latitude         = float(r["current_latitude"])  if pd.notna(r.get("current_latitude"))  else None,
            current_longitude        = float(r["current_longitude"]) if pd.notna(r.get("current_longitude")) else None,
        ))
    db.bulk_save_objects(rows)
    db.flush()
    log.info(f"  ✓ vehicles: {len(rows)}")


# ── 5. Drivers — applies the "5 active per district" rule ────────────────────
def seed_drivers(db: Session):
    """
    The CSV ships ten "available" drivers per district. The product spec
    calls for exactly five active per district at boot, with the rest off-
    duty so the fleet manager has off-duty drivers to demo the activation
    flow on the driver-management dashboard.

    Rule applied:
      For each district, sort the available drivers by hours_driven
      ascending (freshest first), keep the first five as available, and
      flip the rest to off_duty. Drivers already off_duty in the CSV stay
      off_duty.
    """
    df = _read("drivers.csv")

    by_district = defaultdict(list)
    for _, r in df.iterrows():
        district = str(r.get("district", "")) if pd.notna(r.get("district")) else ""
        by_district[district].append(r)

    rows = []
    flipped_to_off_duty = 0
    for district, drv_list in by_district.items():
        available = [d for d in drv_list if str(d.get("status", "")).lower() == "available"]
        others    = [d for d in drv_list if str(d.get("status", "")).lower() != "available"]

        available_sorted = sorted(
            available,
            key=lambda d: float(d["hours_driven_this_period"]) if pd.notna(d.get("hours_driven_this_period")) else 0.0,
        )
        for i, r in enumerate(available_sorted):
            status = "available" if i < 5 else "off_duty"
            if status == "off_duty":
                flipped_to_off_duty += 1
            rows.append(_make_driver_row(r, status_override=status))

        for r in others:
            rows.append(_make_driver_row(r))

    db.bulk_save_objects(rows)
    db.flush()
    log.info(
        f"  ✓ drivers: {len(rows)}  "
        f"({flipped_to_off_duty} flipped to off_duty to enforce 5-active-per-district)"
    )


def _make_driver_row(r, status_override: str = None) -> Driver:
    status = (status_override or str(r.get("status", "available"))).lower()
    if status not in ("available", "on_trip", "off_duty", "suspended"):
        status = "available"
    cv = r.get("current_vehicle_id")
    cv = str(cv) if pd.notna(cv) else None
    return Driver(
        driver_id                = str(r["driver_id"]),
        name                     = str(r["name"]),
        license_number           = str(r["license_number"]),
        status                   = status,
        hours_driven_this_period = float(r["hours_driven_this_period"]) if pd.notna(r.get("hours_driven_this_period")) else 0.0,
        hours_period_start       = _parse_dt(r.get("hours_period_start")) or datetime.now(),
        current_vehicle_id       = cv,
        district                 = str(r["district"]) if pd.notna(r.get("district")) else None,
        parking_lot_id           = str(r["parking_lot_id"]) if pd.notna(r.get("parking_lot_id")) else None,
        home_location            = str(r["location"]) if pd.notna(r.get("location")) else None,
    )


# ── 6. Users ──────────────────────────────────────────────────────────────────
def seed_users(db: Session):
    """
    Maps the new users.csv into the User table.

    Role mapping rules:
      - role=admin_manager + position_title=Director    → admin_manager, tier A
      - role=admin_manager + position_title=Admin Manager → admin_manager, tier B
      - role=employee     + position_title=HR Employee  → hr_employee
      - role=fleet_manager                              → fleet_manager
      - everyone else                                   → employee, tier C

    Every seeded user gets DEMO_PASSWORD_HASH so the login-page demo
    buttons can sign them in without further setup.
    """
    df = _read("users.csv")
    valid_ministries = {m.ministry_id for m in db.query(Ministry.ministry_id).all()}

    rows = []
    for _, r in df.iterrows():
        raw_role = str(r.get("role", "employee")).lower()
        title    = str(r.get("position_title", "")) if pd.notna(r.get("position_title")) else ""

        role, tier = _resolve_role_and_tier(raw_role, title)

        mid = str(r["ministry_id"]) if pd.notna(r.get("ministry_id")) else None
        if mid and mid not in valid_ministries:
            mid = None

        rows.append(User(
            user_id        = str(r["user_id"]),
            name           = str(r["name"]),
            email          = str(r["email"]),
            password_hash  = DEMO_PASSWORD_HASH,
            role           = role,
            position_title = title or None,
            office_district= str(r["office_district"]) if pd.notna(r.get("office_district")) else None,
            phone          = str(r["phone"]) if pd.notna(r.get("phone")) else None,
            ministry_id    = mid,
            priority_tier  = tier,
            is_active      = str(r.get("employment_status", "active")).lower() == "active",
        ))

    chunk = 500
    for i in range(0, len(rows), chunk):
        db.bulk_save_objects(rows[i:i + chunk])
        db.commit()
    log.info(f"  ✓ users: {len(rows)}")


def _resolve_role_and_tier(raw_role: str, position_title: str):
    title_lower = (position_title or "").lower()
    if "director" in title_lower:
        return "admin_manager", "A"
    if "hr" in title_lower:
        return "hr_employee", "C"
    if raw_role == "admin_manager":
        return "admin_manager", "B"
    if raw_role == "fleet_manager":
        return "fleet_manager", "A"
    if raw_role == "driver":
        return "driver", "C"
    return "employee", "C"


# ── Master seeder ─────────────────────────────────────────────────────────────
def seed_all(db: Session):
    log.info("[GovRide Seed] Starting small-set CSV seed...")
    try:
        seed_parking_lots(db)
        seed_ministries(db)
        seed_ministry_budgets(db)
        seed_vehicles(db)
        seed_drivers(db)
        seed_users(db)
        db.commit()
        log.info("[GovRide Seed] ✅ All CSV data committed successfully.")
    except Exception:
        db.rollback()
        log.exception("[GovRide Seed] ❌ Seed failed — transaction rolled back.")
        raise


# ── CLI entry point ───────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(levelname)s  %(message)s")
    from database.schema import SessionLocal, create_all_tables
    create_all_tables()
    db = SessionLocal()
    try:
        seed_all(db)
    finally:
        db.close()
