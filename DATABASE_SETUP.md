# GovRide AI — Database Setup Guide

This guide connects the GovRide backend to **PostgreSQL** (primary) following the architecture in `DATABASE & DATA PIPELINE ARCHITECTURE: GOVRIDE AI`.

---

## Architecture Summary

| Layer | Engine | What lives here |
|---|---|---|
| Transactional (ACID) | **PostgreSQL** | Users, ministries, trips, billing, maintenance, notifications, AI predictions |
| Telemetry / GPS | **ClickHouse** | GPS pings (every 120s), sensor events, terrain data — append-only |

This guide covers PostgreSQL. ClickHouse setup is in the commented section of `docker-compose.yml`.

---

## Step 1 — Install Dependencies

```bash
cd backend/
pip install -r requirements.txt
```

New packages added vs the original `requirements.txt`:
- `sqlalchemy` — ORM + query engine
- `psycopg2-binary` — PostgreSQL sync driver
- `asyncpg` — PostgreSQL async driver (for future async migration)
- `alembic` — schema version control / migrations
- `python-dotenv` — reads `.env` into environment on startup

---

## Step 2 — Start the Database

### Option A: Docker (recommended for local dev)

```bash
# From the backend/ directory (where docker-compose.yml lives):
docker compose up -d

# Verify it's running:
docker compose ps

# pgAdmin UI (optional):
# Open http://localhost:5050 → admin@govride.ls / admin
# Add server: host=govride_postgres, port=5432, user=govride_user, pass=govride_pass
```

### Option B: Existing PostgreSQL server

Create the database and user manually:

```sql
-- Run as a PostgreSQL superuser (e.g. psql -U postgres)
CREATE USER govride_user WITH PASSWORD 'govride_pass';
CREATE DATABASE govride_db OWNER govride_user;
GRANT ALL PRIVILEGES ON DATABASE govride_db TO govride_user;
```

---

## Step 3 — Configure Environment Variables

```bash
# Copy the example file:
cp .env.example .env

# Edit .env with your actual credentials:
DATABASE_URL=postgresql://govride_user:govride_pass@localhost:5432/govride_db
```

**Never commit `.env` to git.** Add it to `.gitignore`:

```
echo ".env" >> .gitignore
```

---

## Step 4 — Run Database Migrations (Alembic)

Alembic tracks schema changes so you can evolve the database safely without dropping tables.

```bash
cd backend/

# First time only — initialise Alembic (already done if alembic/ folder exists):
# alembic init alembic

# Generate the first migration from your ORM models:
alembic revision --autogenerate -m "initial_schema"

# Apply the migration to the database:
alembic upgrade head

# Verify:
alembic history
alembic current
```

### Going forward — every time you change schema.py:

```bash
alembic revision --autogenerate -m "describe_your_change"
alembic upgrade head
```

---

## Step 5 — Apply the main.py Patch

Open `main_patch.py` and apply the three changes described there to `main.py`:

1. Add `load_dotenv()` at the top
2. Wire `create_all_tables()` + `seed_default_data()` into the lifespan
3. Uncomment the `db_router` import and `app.include_router(db_router)`

---

## Step 6 — Start the App & Verify

```bash
cd backend/
uvicorn main:app --reload --port 8000
```

You should see in the console:
```
[GovRide DB] All tables created on: localhost:5432/govride_db
[GovRide DB] Default data seeded.
INFO:     Application startup complete.
```

Check the DB status endpoint:
```bash
curl http://localhost:8000/db/status
```

Expected response:
```json
{
  "success": true,
  "connected": true,
  "database_url": "localhost:5432/govride_db",
  "engine_type": "postgresql",
  "table_counts": {
    "ministries": 4,
    "users": 0,
    "vehicles": 0,
    "drivers": 0,
    "trips": 0,
    "billing": 0,
    "maintenance": 0
  }
}
```

---

## File Structure After Setup

```
backend/
├── .env                     ← your local credentials (git-ignored)
├── .env.example             ← template committed to git
├── alembic.ini              ← Alembic config
├── alembic/
│   ├── env.py               ← reads .env, imports Base for autogenerate
│   └── versions/            ← auto-generated migration files
│       └── xxxx_initial_schema.py
├── database/
│   ├── schema.py            ← SQLAlchemy ORM models (all tables)
│   ├── crud.py              ← CRUD operations (CQRS pattern)
│   └── api/
│       └── db_api.py        ← FastAPI /db/* endpoints
├── docker-compose.yml       ← PostgreSQL + pgAdmin containers
├── main.py                  ← FastAPI app (patched)
└── requirements.txt         ← updated with DB dependencies
```

---

## CQRS Usage Pattern (from the architecture doc)

```python
# WRITE — always use the primary DB session
from database.schema import get_db
from database import crud

@router.post("/trips")
def create_trip(data: TripIn, db: Session = Depends(get_db)):
    return crud.create_trip(db, data)

# READ (reporting) — use replica session when available
# from database.schema import get_replica_db  ← add this once replica is set up
@router.get("/reports/spend")
def spend_report(ministry_id: str, db: Session = Depends(get_db)):
    return crud.get_ministry_spend_by_month(db, ministry_id)
```

---

## Troubleshooting

| Error | Likely cause | Fix |
|---|---|---|
| `psycopg2.OperationalError: could not connect` | DB not running or wrong URL | `docker compose up -d`, check `.env` |
| `sqlalchemy.exc.NoSuchTableError` | Migrations not applied | `alembic upgrade head` |
| `ModuleNotFoundError: dotenv` | Missing install | `pip install python-dotenv` |
| App starts but uses SQLite | `.env` not loaded / `DATABASE_URL` not set | Check `load_dotenv()` is before imports in `main.py` |
| `alembic: command not found` | Alembic not installed | `pip install alembic` |
