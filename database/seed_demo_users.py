"""
database/seed_demo_users.py
----------------------------
Post-seed step that creates the demo accounts the login page needs.

After the small-set CSV seed has run we have:
  • 99 ministry staff (USR-001 … USR-099) covering all 3 ministries
  • 1 fleet manager (USR-100, Masechaba Nkosi)
  • 160 drivers (DRV-001 … DRV-160), 50 active (5 per district)

But drivers in the CSV are *not* user accounts — they have no email
or password. To support driver-side login on the dashboard, we mint
five Driver login accounts here, one per district capital, mapping each
to the freshest available driver in that district.

Standby providers stay registered into the in-memory pool used by the
standby-market engine (unchanged from the previous demo seed).

Idempotent — safe to call repeatedly. Skips any user_id that already
exists.
"""

import hashlib
import logging
from typing import Optional

log = logging.getLogger("govride.seed_demo")

# Same hash as seed_csv_data.DEMO_PASSWORD_HASH so all demo accounts
# accept the same demo password.
_DEMO_PASSWORD_HASH = hashlib.sha256("demo123".encode()).hexdigest()


# ── Driver login accounts ─────────────────────────────────────────────────────
# Five drivers mapped to district capitals so the login page can show
# realistic regional demo accounts. Selected by querying the DB at
# seed time — see _select_demo_drivers() below.

_DEMO_DRIVER_DISTRICTS = [
    "Maseru", "Berea", "Leribe", "Mafeteng", "Mokhotlong",
]


def _select_demo_drivers(db) -> list:
    """
    Picks one available driver per demo district. Returns a list of
    (driver_row, ministry_id_or_None) pairs ready to be turned into
    user accounts.
    """
    from database.schema import Driver

    chosen = []
    for district in _DEMO_DRIVER_DISTRICTS:
        drv = (
            db.query(Driver)
              .filter(Driver.district == district)
              .filter(Driver.status == "available")
              .order_by(Driver.hours_driven_this_period.asc())
              .first()
        )
        if drv:
            chosen.append(drv)
    return chosen


# ── Standby provider definitions (unchanged in spirit) ───────────────────────
DEMO_STANDBY_POOL = [
    {"provider_id": "DEMO-SBP-001", "name": "Teboho Letsie",
     "vehicle_type": "sedan",   "rate_per_km": 8.50, "status": "available"},
    {"provider_id": "DEMO-SBP-002", "name": "Matsepho Mokoena",
     "vehicle_type": "suv",     "rate_per_km": 10.00, "status": "available"},
    {"provider_id": "DEMO-SBP-003", "name": "Nkopane Ramoeli",
     "vehicle_type": "4x4",     "rate_per_km": 12.00, "status": "available"},
    {"provider_id": "DEMO-SBP-004", "name": "Limakatso Theko",
     "vehicle_type": "minibus", "rate_per_km": 9.00,  "status": "available"},
]


def seed_demo_users(db) -> dict:
    """
    Creates five driver login accounts + four standby provider user accounts.
    The 99 ministry-staff accounts and the fleet manager (USR-100) are
    seeded by seed_csv_data.seed_users(); we don't duplicate them here.
    """
    from database.schema import User

    drivers = _select_demo_drivers(db)
    if not drivers:
        log.warning(
            "[DemoSeed] No drivers found in the DB yet — skipping demo "
            "driver-login seed. (CSV seed must run first.)"
        )
        return {"status": "skipped", "reason": "drivers not yet seeded"}

    created = 0
    skipped = 0

    for drv in drivers:
        # Stable user_id derived from driver_id so re-runs are idempotent
        user_id = f"USR-{drv.driver_id}"          # e.g. USR-DRV-001

        # Email derived from name (all-lowercase, dots, no diacritics)
        first = drv.name.split()[0].lower().replace("'", "")
        # Use stable "firstname.d@fleet.gov.ls" format so the login page
        # (which fetches real user accounts) always shows the correct email.
        email = f"{first}.d@fleet.gov.ls"

        if db.query(User).filter(
            (User.user_id == user_id) |
            (User.email == email)
        ).first():
            skipped += 1
            continue

        db.add(User(
            user_id        = user_id,
            name           = drv.name,
            email          = email,
            password_hash  = _DEMO_PASSWORD_HASH,
            role           = "driver",
            position_title = "Driver",
            office_district= drv.district,
            ministry_id    = None,
            driver_id      = drv.driver_id,
            priority_tier  = "C",
            is_active      = True,
        ))
        created += 1

    db.commit()
    log.info(f"[DemoSeed] Demo driver accounts: {created} created, {skipped} already existed")

    # ── Standby provider user accounts ────────────────────────────────────────
    standby_created = 0
    standby_skipped = 0
    for p in DEMO_STANDBY_POOL:
        user_id = p['provider_id']  # Use provider_id as the standby provider user_id for consistency
        legacy_user_id = f"USR-{user_id}"

        # Email derived from name (all-lowercase, dots, no diacritics)
        first = p["name"].split()[0].lower().replace("'", "")
        email = f"{first}.sp@private.ls"

        if db.query(User).filter(
            (User.user_id == user_id) |
            (User.user_id == legacy_user_id) |
            (User.email == email)
        ).first():
            standby_skipped += 1
            continue

        db.add(User(
            user_id        = user_id,
            name           = p["name"],
            email          = email,
            password_hash  = _DEMO_PASSWORD_HASH,
            role           = "standby_provider",
            position_title = "Private Vehicle Operator",
            office_district= "Maseru",  # Default to capital
            ministry_id    = None,
            driver_id      = None,
            priority_tier  = "C",
            is_active      = True,
        ))
        standby_created += 1

    db.commit()
    log.info(f"[DemoSeed] Demo standby provider accounts: {standby_created} created, {standby_skipped} already existed")

    _register_standby_pool()

    return {
        "status": "ok",
        "drivers_created": created,
        "drivers_skipped": skipped,
        "standby_created": standby_created,
        "standby_skipped": standby_skipped,
    }


def _register_standby_pool():
    """Mirror demo standby providers into the standby market engine's pool."""
    try:
        from fleet_management.engines.standby_market_engine import (
            STANDBY_PROVIDERS, StandbyProvider, VehicleType,
        )
        existing_ids = {p.provider_id for p in STANDBY_PROVIDERS}
        added = 0
        for p in DEMO_STANDBY_POOL:
            if p["provider_id"] in existing_ids:
                continue
            try:
                vtype = VehicleType(p["vehicle_type"])
            except ValueError:
                vtype = VehicleType.SEDAN
            STANDBY_PROVIDERS.append(StandbyProvider(
                provider_id    = p["provider_id"],
                name           = p["name"],
                driver_name    = p["name"],
                phone_number   = "+26650000000",
                vehicle_type   = vtype,
                capacity       = 4,
                latitude       = -29.3142,
                longitude      = 27.4869,
                reliability_score = 1.0,
                is_available   = True,
            ))
            added += 1
        if added:
            log.info(f"[DemoSeed] Registered {added} demo standby providers into pool")
    except Exception as exc:
        log.warning(f"[DemoSeed] Could not register standby pool: {exc}")
