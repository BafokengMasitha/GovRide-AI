"""
database/schema.py
-------------------
PostgreSQL Database Schema for GovRide AI.

Design reference: "DATABASE & DATA PIPELINE ARCHITECTURE: GOVRIDE AI"

Architecture:
  PostgreSQL  — All relational transactional data (ACID-compliant)
    - ministries, users, vehicles, drivers, trips, billing, maintenance,
      tokens, standby_providers, notifications, ai_predictions, audit_log

  ClickHouse  — Telemetry (GPS pings, sensor events) — schema defined separately

This module defines:
  1. SQLAlchemy ORM models (all tables)
  2. Alembic migration helpers
  3. Connection engine factory
  4. Session management

Design principles from the doc:
  - CQRS separation: write via models, read via optimised queries
  - Every trip write locks the vehicle atomically (ACID guarantee)
  - Replica reads for reporting queries (separate session)
  - Telemetry (GPS) intentionally NOT stored in PostgreSQL

Connection:
  Set DATABASE_URL environment variable:
    postgresql+asyncpg://user:password@host:5432/govride_db
  Or synchronous:
    postgresql://user:password@host:5432/govride_db

  Default falls back to SQLite for development:
    sqlite:///./govride_dev.db
"""

import os
from datetime import datetime
from typing import Optional
from sqlalchemy import (
    create_engine, Column, String, Float, Integer, Boolean,
    DateTime, ForeignKey, Text, Enum as SAEnum, JSON,
    Index, UniqueConstraint, CheckConstraint, event
)
from sqlalchemy.orm import DeclarativeBase, relationship, sessionmaker, Session
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
import uuid
from dotenv import load_dotenv

load_dotenv()


# ══════════════════════════════════════════════════════════════
# CONNECTION SETUP
# ══════════════════════════════════════════════════════════════

DATABASE_URL = os.getenv("DATABASE_URL")

_is_sqlite = DATABASE_URL.startswith("sqlite")

if _is_sqlite:
    # SQLite: allow 30-second wait for locks, allow cross-thread use.
    # pool_size/max_overflow don't apply to SQLite — use a single shared connection.
    from sqlalchemy.pool import StaticPool
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=StaticPool,
        echo=False,
    )
    # Enable WAL mode so reads are not blocked while the seed write is running.
    @event.listens_for(engine, "connect")
    def _set_wal_mode(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA journal_mode=WAL")
        dbapi_conn.execute("PRAGMA synchronous=NORMAL")
        dbapi_conn.execute("PRAGMA busy_timeout=30000")
else:
    engine = create_engine(
        DATABASE_URL,
        echo=False,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Session:
    """FastAPI dependency — yields a DB session and closes it after request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ══════════════════════════════════════════════════════════════
# BASE
# ══════════════════════════════════════════════════════════════

class Base(DeclarativeBase):
    pass


def _gen_uuid():
    return str(uuid.uuid4())


# ══════════════════════════════════════════════════════════════
# TABLE: ministries
# Design: Each ministry has employees and an admin_manager.
# ══════════════════════════════════════════════════════════════

class Ministry(Base):
    __tablename__ = "ministries"

    ministry_id   = Column(String(20), primary_key=True, default=_gen_uuid)
    name          = Column(String(120), nullable=False)
    tier          = Column(SAEnum("critical","high","standard","administrative", name="ministry_tier_enum"),
                           nullable=False, default="standard")
    priority_multiplier = Column(Float, nullable=False, default=1.0)
    annual_budget_lsl   = Column(Float, nullable=True)   # Optional ministry budget
    created_at    = Column(DateTime, default=func.now(), nullable=False)
    is_active     = Column(Boolean, default=True, nullable=False)

    # Relations
    users         = relationship("User", back_populates="ministry", foreign_keys="User.ministry_id")
    trips         = relationship("TripRecord", back_populates="ministry")
    billing_records = relationship("BillingRecord", back_populates="ministry")
    budgets       = relationship("MinistryBudget", back_populates="ministry")

    __table_args__ = (
        Index("ix_ministries_tier", "tier"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: ministry_budgets
# Tracks budget allocation and spending per ministry per period.
# ══════════════════════════════════════════════════════════════

class MinistryBudget(Base):
    __tablename__ = "ministry_budgets"

    budget_id      = Column(String(36), primary_key=True, default=_gen_uuid)
    ministry_id    = Column(String(20), ForeignKey("ministries.ministry_id"), nullable=False)
    period_label   = Column(String(20), nullable=False)   # e.g. "2025-Q1", "2025-01"
    period_start   = Column(DateTime, nullable=False)
    period_end     = Column(DateTime, nullable=False)
    budget_lsl     = Column(Float, nullable=False)
    spent_lsl      = Column(Float, nullable=False, default=0.0)
    created_by     = Column(String(36), nullable=True)
    created_at     = Column(DateTime, default=func.now(), nullable=False)
    updated_at     = Column(DateTime, default=func.now(), onupdate=func.now())
    notes          = Column(Text, nullable=True)

    ministry       = relationship("Ministry", back_populates="budgets")

    __table_args__ = (
        UniqueConstraint("ministry_id", "period_label", name="uq_ministry_period"),
        Index("ix_budgets_ministry", "ministry_id"),
        Index("ix_budgets_period", "period_label"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: users
# All system actors: employees, admins, fleet managers, drivers, directors.
# ══════════════════════════════════════════════════════════════

class User(Base):
    __tablename__ = "users"

    user_id       = Column(String(36), primary_key=True, default=_gen_uuid)
    name          = Column(String(120), nullable=False)
    email         = Column(String(200), nullable=False)
    password_hash = Column(String(64), nullable=False)
    role          = Column(SAEnum("employee","hr_employee","admin_manager","fleet_manager","driver","driver","standby_provider",'director', name="user_role_enum"),
                           nullable=False)
    # ── Display-only metadata from the new small seed set (2026-04-26).
    # position_title preserves the human-readable title (e.g. "Director",
    # "HR Employee", "Admin Manager"). The role enum is the authority for
    # capability checks; position_title is shown in the UI and used to
    # surface "Director" priority demo users on the login page.
    position_title = Column(String(80),  nullable=True)
    office_district = Column(String(40), nullable=True)
    phone          = Column(String(30),  nullable=True)
    ministry_id   = Column(String(20), ForeignKey("ministries.ministry_id"), nullable=True)
    driver_id     = Column(String(36), ForeignKey("drivers.driver_id"), nullable=True)
    priority_tier = Column(SAEnum("A","B","C", name="priority_tier_enum"), nullable=True, default="C")
    is_active     = Column(Boolean, default=True, nullable=False)
    created_at    = Column(DateTime, default=func.now(), nullable=False)
    last_login_at = Column(DateTime, nullable=True)

    # Relations
    ministry      = relationship("Ministry", back_populates="users", foreign_keys=[ministry_id])
    trips_requested = relationship("TripRecord", back_populates="employee", foreign_keys="TripRecord.user_id")
    trips_approved  = relationship("TripRecord", back_populates="approver", foreign_keys="TripRecord.approved_by")

    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        Index("ix_users_email", "email"),
        Index("ix_users_role", "role"),
        Index("ix_users_ministry", "ministry_id"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: parking_lots
# Per-district government fleet parks (Lesotho's 10 districts).
# Each parking lot anchors vehicles and drivers to a district so the
# fleet manager dashboard can show per-district breakdowns and the
# allocation engine can prefer geographically-local resources.
# Added 2026-04-26 with the small seed-set rollout.
# ══════════════════════════════════════════════════════════════

class ParkingLot(Base):
    __tablename__ = "parking_lots"

    parking_lot_id    = Column(String(20),  primary_key=True)
    parking_lot_name  = Column(String(120), nullable=False)
    district          = Column(String(40),  nullable=False)
    capital           = Column(String(40),  nullable=True)
    capacity          = Column(Integer,     nullable=False, default=25)
    terrain_profile   = Column(SAEnum("urban","flat","hilly","mountainous", name="lot_terrain_enum"),
                                nullable=False, default="urban")
    latitude          = Column(Float, nullable=True)
    longitude         = Column(Float, nullable=True)
    status            = Column(SAEnum("active","inactive", name="lot_status_enum"),
                                nullable=False, default="active")
    created_at        = Column(DateTime, default=func.now(), nullable=False)

    # Relations — back-populated from Vehicle/Driver below
    vehicles          = relationship("Vehicle", back_populates="parking_lot")
    drivers           = relationship("Driver",  back_populates="parking_lot")

    __table_args__ = (
        Index("ix_lots_district", "district"),
        Index("ix_lots_status",   "status"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: vehicles
# Government vehicle pool. status changes are ACID-compliant.
# Design: "Postgres ensures the corresponding Vehicle #12 is marked
#  UNAVAILABLE so no other ministry can book it."
# ══════════════════════════════════════════════════════════════

class Vehicle(Base):
    __tablename__ = "vehicles"

    vehicle_id             = Column(String(36), primary_key=True, default=_gen_uuid)
    registration_number    = Column(String(30), nullable=False, unique=True)
    vehicle_type           = Column(SAEnum("sedan","suv","4x4","minibus","truck", name="vehicle_type_enum"),
                                    nullable=False)
    fuel_type              = Column(SAEnum("petrol","diesel","hybrid","electric", name="fuel_type_enum"),
                                    nullable=False)
    capacity               = Column(Integer, nullable=False)
    current_status         = Column(SAEnum("available","on_trip","maintenance", name="vehicle_status_enum"),
                                    nullable=False, default="available")
    readiness_score        = Column(Float, nullable=False, default=1.0)
    odometer_km            = Column(Float, nullable=False, default=0.0)
    last_service_odometer_km = Column(Float, nullable=False, default=0.0)
    last_service_date      = Column(DateTime, nullable=True)
    manufacture_date       = Column(DateTime, nullable=True)
    location               = Column(String(120), nullable=True)
    # ── Geographic-distribution metadata (added 2026-04-26 to support the
    # 10-district small seed set; populated from parking_lots.csv during seeding).
    # district is a free-text column, NOT a FK, so it survives renames without
    # breaking historical billing rows.
    district               = Column(String(40),  nullable=True)
    parking_lot_id         = Column(String(20),  ForeignKey("parking_lots.parking_lot_id"), nullable=True)
    current_latitude       = Column(Float, nullable=True)
    current_longitude      = Column(Float, nullable=True)
    ministry_id            = Column(String(20), ForeignKey("ministries.ministry_id"), nullable=True)
    created_at             = Column(DateTime, default=func.now(), nullable=False)
    updated_at             = Column(DateTime, default=func.now(), onupdate=func.now())

    # Relations
    trips                  = relationship("TripRecord", back_populates="vehicle")
    maintenance_tasks      = relationship("MaintenanceTask", back_populates="vehicle")
    parking_lot            = relationship("ParkingLot", back_populates="vehicles")

    __table_args__ = (
        CheckConstraint("readiness_score >= 0.0 AND readiness_score <= 1.0", name="chk_readiness"),
        CheckConstraint("odometer_km >= 0.0", name="chk_odometer"),
        Index("ix_vehicles_status", "current_status"),
        Index("ix_vehicles_type", "vehicle_type"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: drivers
# Government fleet drivers.
# ══════════════════════════════════════════════════════════════

class Driver(Base):
    __tablename__ = "drivers"

    driver_id              = Column(String(36), primary_key=True, default=_gen_uuid)
    name                   = Column(String(120), nullable=False)
    license_number         = Column(String(50), nullable=False, unique=True)
    status                 = Column(SAEnum("available","on_trip","off_duty","suspended",
                                           name="driver_status_enum"),
                                    nullable=False, default="available")
    hours_driven_this_period = Column(Float, nullable=False, default=0.0)
    hours_period_start     = Column(DateTime, nullable=False, default=func.now())
    current_vehicle_id     = Column(String(36), ForeignKey("vehicles.vehicle_id"), nullable=True)
    # ── Geographic-distribution metadata (added 2026-04-26).
    # district drives the "5 active per district" rule enforced at seed time
    # and used by the fleet-manager driver-management dashboard.
    district               = Column(String(40),  nullable=True)
    parking_lot_id         = Column(String(20),  ForeignKey("parking_lots.parking_lot_id"), nullable=True)
    home_location          = Column(String(120), nullable=True)
    license_number_extra   = Column(String(50),  nullable=True)   # spare slot for future
    created_at             = Column(DateTime, default=func.now(), nullable=False)
    updated_at             = Column(DateTime, default=func.now(), onupdate=func.now())

    # Relations
    trips                  = relationship("TripRecord", back_populates="driver",
                                          foreign_keys="TripRecord.assigned_driver_id")
    user_account           = relationship("User", back_populates=None,
                                          foreign_keys="User.driver_id", uselist=False)
    parking_lot            = relationship("ParkingLot", back_populates="drivers")

    __table_args__ = (
        CheckConstraint("hours_driven_this_period >= 0", name="chk_hours"),
        Index("ix_drivers_status", "status"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: trips
# The central table. Every trip lifecycle event updates this row.
# Design: "Postgres handles complex relational joins."
# ══════════════════════════════════════════════════════════════

class TripRecord(Base):
    __tablename__ = "trips"

    trip_id                = Column(String(36), primary_key=True, default=_gen_uuid)

    # Core references
    user_id                = Column(String(36), ForeignKey("users.user_id"), nullable=False)
    ministry_id            = Column(String(20), ForeignKey("ministries.ministry_id"), nullable=True)

    # Trip details
    pickup_location        = Column(String(300), nullable=False)
    destination            = Column(String(300), nullable=False)
    trip_date              = Column(DateTime, nullable=False)
    purpose                = Column(Text, nullable=False)
    passengers             = Column(Integer, nullable=False, default=1)

    # Lifecycle status
    status                 = Column(SAEnum("pending","approved","rejected","allocated","ongoing",
                                           "arriving","completed","cancelled",
                                           name="trip_status_enum"),
                                    nullable=False, default="pending")

    # Admin approval
    approved_by            = Column(String(36), ForeignKey("users.user_id"), nullable=True)
    approved_at            = Column(DateTime, nullable=True)
    rejection_reason       = Column(Text, nullable=True)

    # Fleet allocation
    assigned_vehicle_id    = Column(String(36), ForeignKey("vehicles.vehicle_id"), nullable=True)
    assigned_driver_id     = Column(String(36), ForeignKey("drivers.driver_id"), nullable=True)
    allocated_by           = Column(String(100), nullable=True)
    allocated_at           = Column(DateTime, nullable=True)
    token_id               = Column(String(36), nullable=True)

    # Priority & GIS
    priority_score         = Column(Float, nullable=True)
    terrain_difficulty_score = Column(Float, nullable=True)
    vehicle_hint           = Column(String(30), nullable=True)
    distance_km            = Column(Float, nullable=True)

    # Lifecycle timestamps
    created_at             = Column(DateTime, default=func.now(), nullable=False)
    started_at             = Column(DateTime, nullable=True)
    arrived_at             = Column(DateTime, nullable=True)
    completed_at           = Column(DateTime, nullable=True)

    # GPS summary (not the full track — that's in ClickHouse)
    start_latitude         = Column(Float, nullable=True)
    start_longitude        = Column(Float, nullable=True)
    end_latitude           = Column(Float, nullable=True)
    end_longitude          = Column(Float, nullable=True)
    gps_points_count       = Column(Integer, nullable=True, default=0)

    # Fuel
    actual_fuel_litres     = Column(Float, nullable=True)
    fuel_cost_lsl          = Column(Float, nullable=True)

    # Report
    report_generated       = Column(Boolean, default=False, nullable=False)
    report_generated_at    = Column(DateTime, nullable=True)

    updated_at             = Column(DateTime, default=func.now(), onupdate=func.now())

    # Relations
    employee               = relationship("User", back_populates="trips_requested", foreign_keys=[user_id])
    approver               = relationship("User", back_populates="trips_approved", foreign_keys=[approved_by])
    vehicle                = relationship("Vehicle", back_populates="trips")
    driver                 = relationship("Driver", back_populates="trips", foreign_keys=[assigned_driver_id])
    ministry               = relationship("Ministry", back_populates="trips")
    billing                = relationship("BillingRecord", back_populates="trip", uselist=False)
    token                  = relationship("TripToken", back_populates="trip", uselist=False)

    __table_args__ = (
        Index("ix_trips_user",     "user_id"),
        Index("ix_trips_status",   "status"),
        Index("ix_trips_ministry", "ministry_id"),
        Index("ix_trips_date",     "trip_date"),
        Index("ix_trips_vehicle",  "assigned_vehicle_id"),
        Index("ix_trips_driver",   "assigned_driver_id"),
        Index("ix_trips_created",  "created_at"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: trip_tokens
# Secure authentication tokens issued after allocation.
# ══════════════════════════════════════════════════════════════

class TripToken(Base):
    __tablename__ = "trip_tokens"

    token_id      = Column(String(36), primary_key=True, default=_gen_uuid)
    trip_id       = Column(String(36), ForeignKey("trips.trip_id"), nullable=False, unique=True)
    token_value   = Column(String(64), nullable=False)
    mode          = Column(SAEnum("qr","text", name="token_mode_enum"), nullable=False, default="text")
    issued_at     = Column(DateTime, default=func.now(), nullable=False)
    expires_at    = Column(DateTime, nullable=False)
    is_used       = Column(Boolean, default=False, nullable=False)
    used_at       = Column(DateTime, nullable=True)

    trip          = relationship("TripRecord", back_populates="token")

    __table_args__ = (
        Index("ix_tokens_trip",   "trip_id"),
        Index("ix_tokens_value",  "token_value"),
        Index("ix_tokens_active", "is_used", "expires_at"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: billing_records
# CPK billing for each completed trip.
# ══════════════════════════════════════════════════════════════

class BillingRecord(Base):
    __tablename__ = "billing_records"

    billing_id       = Column(String(36), primary_key=True, default=_gen_uuid)
    trip_id          = Column(String(36), ForeignKey("trips.trip_id"), nullable=False, unique=True)
    ministry_id      = Column(String(20), ForeignKey("ministries.ministry_id"), nullable=False)
    vehicle_id       = Column(String(36), nullable=True)
    vehicle_type     = Column(String(20), nullable=True)
    driver_id        = Column(String(36), nullable=True)
    category         = Column(SAEnum("government","private_provider", name="billing_category_enum"),
                               nullable=False, default="government")
    start_km         = Column(Float, nullable=False)
    end_km           = Column(Float, nullable=False)
    distance_km      = Column(Float, nullable=False)
    rate_per_km      = Column(Float, nullable=False)
    trip_cost        = Column(Float, nullable=False)
    provider_id      = Column(String(36), nullable=True)
    provider_payout  = Column(Float, nullable=True)
    month_year       = Column(String(10), nullable=False)  # "YYYY-MM"
    billed_at        = Column(DateTime, default=func.now(), nullable=False)

    trip             = relationship("TripRecord", back_populates="billing")
    ministry         = relationship("Ministry", back_populates="billing_records")

    __table_args__ = (
        Index("ix_billing_ministry",  "ministry_id"),
        Index("ix_billing_month",     "month_year"),
        Index("ix_billing_category",  "category"),
        CheckConstraint("distance_km >= 0", name="chk_billing_distance"),
        CheckConstraint("trip_cost >= 0",   name="chk_billing_cost"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: maintenance_tasks
# Vehicle maintenance records and completion tracking.
# ══════════════════════════════════════════════════════════════

class MaintenanceTask(Base):
    __tablename__ = "maintenance_tasks"

    task_id           = Column(String(36), primary_key=True, default=_gen_uuid)
    vehicle_id        = Column(String(36), ForeignKey("vehicles.vehicle_id"), nullable=False)
    driver_id         = Column(String(36), ForeignKey("drivers.driver_id"), nullable=True)
    # Expanded enum covers both original schema types and CSV seed data types
    maintenance_type  = Column(SAEnum(
                                   "oil_service", "major_service", "safety_inspection",
                                   "tyre_check", "brake_check",
                                   # CSV seed data types
                                   "scheduled_service", "driver_hours", "inspection", "repair",
                                   name="maint_type_enum"),
                                nullable=False)
    status            = Column(SAEnum("not_required","upcoming","due","overdue","completed",
                                       "open","in_progress",
                                       name="maint_status_enum"),
                                nullable=False)
    km_at_trigger     = Column(Float, nullable=True)
    km_since_service  = Column(Float, nullable=True)
    threshold_km      = Column(Float, nullable=True)
    is_open           = Column(Boolean, default=True, nullable=False)
    created_at        = Column(DateTime, default=func.now(), nullable=False)
    completed_at      = Column(DateTime, nullable=True)
    completed_by      = Column(String(36), nullable=True)
    notes             = Column(Text, nullable=True)
    message           = Column(Text, nullable=True)

    vehicle           = relationship("Vehicle", back_populates="maintenance_tasks")

    __table_args__ = (
        Index("ix_maint_vehicle",  "vehicle_id"),
        Index("ix_maint_open",     "is_open"),
        Index("ix_maint_type",     "maintenance_type"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: maintenance_records
# Completed maintenance audit records (one per task completion).
# ══════════════════════════════════════════════════════════════

class MaintenanceRecord(Base):
    __tablename__ = "maintenance_records"

    record_id         = Column(String(36), primary_key=True, default=_gen_uuid)
    task_id           = Column(String(36), ForeignKey("maintenance_tasks.task_id"), nullable=True)
    vehicle_id        = Column(String(36), ForeignKey("vehicles.vehicle_id"), nullable=False)
    driver_id         = Column(String(36), nullable=True)
    task_type         = Column(String(50), nullable=True)
    completed_by      = Column(String(36), nullable=True)
    completed_at      = Column(DateTime, nullable=False, default=func.now())
    km_at_service     = Column(Float, nullable=True)
    notes             = Column(Text, nullable=True)
    created_at        = Column(DateTime, default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_maint_rec_vehicle",   "vehicle_id"),
        Index("ix_maint_rec_task",      "task_id"),
        Index("ix_maint_rec_completed", "completed_at"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: standby_providers
# Private Basotho vehicle providers in the standby market.
# ══════════════════════════════════════════════════════════════

class StandbyProvider(Base):
    __tablename__ = "standby_providers"

    provider_id       = Column(String(36), primary_key=True, default=_gen_uuid)
    name              = Column(String(150), nullable=False)
    driver_name       = Column(String(120), nullable=False)
    phone_number      = Column(String(30), nullable=False)
    vehicle_type      = Column(SAEnum("sedan","suv","4x4","minibus","truck", name="provider_vtype_enum"),
                                nullable=False)
    capacity          = Column(Integer, nullable=False)
    latitude          = Column(Float, nullable=True)
    longitude         = Column(Float, nullable=True)
    reliability_score = Column(Float, nullable=False, default=1.0)
    is_available      = Column(Boolean, default=True, nullable=False)
    current_trip_id   = Column(String(36), nullable=True)
    trips_completed   = Column(Integer, default=0, nullable=False)
    created_at        = Column(DateTime, default=func.now(), nullable=False)
    updated_at        = Column(DateTime, default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_providers_available", "is_available"),
        Index("ix_providers_type",      "vehicle_type"),
        CheckConstraint("reliability_score >= 0 AND reliability_score <= 1", name="chk_reliability"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: notification_logs
# All sent notifications for audit trail.
# ══════════════════════════════════════════════════════════════

class NotificationLog(Base):
    __tablename__ = "notification_logs"

    log_id             = Column(String(36), primary_key=True, default=_gen_uuid)
    recipient_id       = Column(String(36), nullable=False)
    recipient_contact  = Column(String(200), nullable=True)
    notification_type  = Column(String(50), nullable=False)
    channel            = Column(SAEnum("sms","email","in_app", name="notif_channel_enum"),
                                 nullable=False)
    message            = Column(Text, nullable=False)
    status             = Column(SAEnum("sent","failed","queued", name="notif_status_enum"),
                                 nullable=False)
    sent_at            = Column(DateTime, default=func.now(), nullable=False)
    error_message      = Column(Text, nullable=True)

    __table_args__ = (
        Index("ix_notif_recipient", "recipient_id"),
        Index("ix_notif_type",      "notification_type"),
        Index("ix_notif_sent_at",   "sent_at"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: ai_predictions
# Stores demand forecast outputs and fuel anomaly flags.
# Design: "Predictions and anomaly scores are stored in a centralized data lake."
# ══════════════════════════════════════════════════════════════

class AIPrediction(Base):
    __tablename__ = "ai_predictions"

    prediction_id      = Column(String(36), primary_key=True, default=_gen_uuid)
    prediction_type    = Column(SAEnum("demand_forecast","fuel_anomaly", name="ai_pred_type_enum"),
                                 nullable=False)
    trip_id            = Column(String(36), nullable=True)
    predicted_value    = Column(Float, nullable=True)
    actual_value       = Column(Float, nullable=True)
    z_score            = Column(Float, nullable=True)
    anomaly_detected   = Column(Boolean, nullable=True)
    anomaly_severity   = Column(String(20), nullable=True)
    confirmed          = Column(Boolean, nullable=True)
    confirmation_label = Column(String(50), nullable=True)
    confirmed_by       = Column(String(36), nullable=True)
    confirmed_at       = Column(DateTime, nullable=True)
    model_version      = Column(String(20), nullable=True)
    created_at         = Column(DateTime, default=func.now(), nullable=False)
    extra_data         = Column(JSON, nullable=True)

    __table_args__ = (
        Index("ix_ai_type",       "prediction_type"),
        Index("ix_ai_trip",       "trip_id"),
        Index("ix_ai_anomaly",    "anomaly_detected"),
        Index("ix_ai_created",    "created_at"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: audit_log
# Immutable audit trail for every sensitive operation.
# ══════════════════════════════════════════════════════════════

class AuditLog(Base):
    __tablename__ = "audit_log"

    log_id        = Column(String(36), primary_key=True, default=_gen_uuid)
    actor_id      = Column(String(36), nullable=False)
    actor_role    = Column(String(30), nullable=False)
    action        = Column(String(100), nullable=False)
    entity_type   = Column(String(50), nullable=True)
    entity_id     = Column(String(36), nullable=True)
    old_value     = Column(JSON, nullable=True)
    new_value     = Column(JSON, nullable=True)
    ip_address    = Column(String(45), nullable=True)
    user_agent    = Column(Text, nullable=True)
    created_at    = Column(DateTime, default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_audit_actor",   "actor_id"),
        Index("ix_audit_entity",  "entity_type", "entity_id"),
        Index("ix_audit_action",  "action"),
        Index("ix_audit_created", "created_at"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: elevation_tokens
# Admin biweekly priority elevation quota tracking.
# ══════════════════════════════════════════════════════════════

class ElevationToken(Base):
    __tablename__ = "elevation_tokens"

    record_id     = Column(String(36), primary_key=True, default=_gen_uuid)
    admin_id      = Column(String(36), nullable=False)
    tokens_used   = Column(Integer, nullable=False, default=0)
    quota         = Column(Integer, nullable=False, default=3)
    period_start  = Column(DateTime, nullable=False, default=func.now())
    period_end    = Column(DateTime, nullable=True)

    __table_args__ = (
        UniqueConstraint("admin_id", "period_start", name="uq_elev_admin_period"),
        Index("ix_elev_admin", "admin_id"),
    )


# ══════════════════════════════════════════════════════════════
# TABLE: trip_reports (metadata only — PDF stored separately)
# ══════════════════════════════════════════════════════════════

class TripReportRecord(Base):
    __tablename__ = "trip_reports"

    report_id       = Column(String(36), primary_key=True, default=_gen_uuid)
    trip_id         = Column(String(36), nullable=False, unique=True)
    generated_by    = Column(String(36), nullable=True)
    generated_at    = Column(DateTime, default=func.now(), nullable=False)
    pdf_size_bytes  = Column(Integer, nullable=True)
    has_map_snapshot = Column(Boolean, default=False, nullable=False)
    has_billing     = Column(Boolean, default=False, nullable=False)
    has_anomaly_flag = Column(Boolean, default=False, nullable=False)

    __table_args__ = (
        Index("ix_reports_trip",      "trip_id"),
        Index("ix_reports_generated", "generated_at"),
    )


# ══════════════════════════════════════════════════════════════
# DATABASE INIT
# ══════════════════════════════════════════════════════════════

def create_all_tables():
    """Creates all tables. Safe to call multiple times (CREATE IF NOT EXISTS)."""
    Base.metadata.create_all(bind=engine)
    print(f"[GovRide DB] All tables created on: {DATABASE_URL.split('@')[-1] if '@' in DATABASE_URL else DATABASE_URL}")


def drop_all_tables():
    """⚠ DANGER: Drops all tables. Development use only."""
    Base.metadata.drop_all(bind=engine)
    print("[GovRide DB] All tables dropped.")


def seed_default_data(db: Session):
    """
    Seeds the database with CSV data on first run.
    Called at app startup — runs the CSV seeder if the DB is empty.
    """
    if db.query(Ministry).count() > 0:
        print("[GovRide DB] Data already present — skipping seed.")
        return

    try:
        from database.seed_csv_data import seed_all
        seed_all(db)
    except Exception as exc:
        import logging
        logging.getLogger("govride.seed").error(
            f"[GovRide DB] CSV seed failed: {exc}", exc_info=True
        )
        # Do NOT re-raise — app can still run without seed data
