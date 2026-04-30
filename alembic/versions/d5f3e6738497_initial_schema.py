"""initial_schema

Revision ID: d5f3e6738497
Revises: 
Create Date: 2026-04-20 21:03:30.344782
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = 'd5f3e6738497'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    # =========================================================
    # 1. CORE TABLES (no dependencies)
    # =========================================================

    op.create_table('ministries',
        sa.Column('ministry_id', sa.String(length=20), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('tier', sa.Enum('critical', 'high', 'standard', 'administrative', name='ministry_tier_enum'), nullable=False),
        sa.Column('priority_multiplier', sa.Float(), nullable=False),
        sa.Column('annual_budget_lsl', sa.Float(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint('ministry_id')
    )

    op.create_table('audit_log',
        sa.Column('log_id', sa.String(length=36), nullable=False),
        sa.Column('actor_id', sa.String(length=36), nullable=False),
        sa.Column('actor_role', sa.String(length=30), nullable=False),
        sa.Column('action', sa.String(length=100), nullable=False),
        sa.Column('entity_type', sa.String(length=50), nullable=True),
        sa.Column('entity_id', sa.String(length=36), nullable=True),
        sa.Column('old_value', sa.JSON(), nullable=True),
        sa.Column('new_value', sa.JSON(), nullable=True),
        sa.Column('ip_address', sa.String(length=45), nullable=True),
        sa.Column('user_agent', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('log_id')
    )

    op.create_table('ai_predictions',
        sa.Column('prediction_id', sa.String(length=36), nullable=False),
        sa.Column('prediction_type', sa.Enum('demand_forecast', 'fuel_anomaly', name='ai_pred_type_enum'), nullable=False),
        sa.Column('trip_id', sa.String(length=36), nullable=True),
        sa.Column('predicted_value', sa.Float(), nullable=True),
        sa.Column('actual_value', sa.Float(), nullable=True),
        sa.Column('z_score', sa.Float(), nullable=True),
        sa.Column('anomaly_detected', sa.Boolean(), nullable=True),
        sa.Column('anomaly_severity', sa.String(length=20), nullable=True),
        sa.Column('confirmed', sa.Boolean(), nullable=True),
        sa.Column('confirmation_label', sa.String(length=50), nullable=True),
        sa.Column('confirmed_by', sa.String(length=36), nullable=True),
        sa.Column('confirmed_at', sa.DateTime(), nullable=True),
        sa.Column('model_version', sa.String(length=20), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('extra_data', sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint('prediction_id')
    )

    op.create_table('elevation_tokens',
        sa.Column('record_id', sa.String(length=36), nullable=False),
        sa.Column('admin_id', sa.String(length=36), nullable=False),
        sa.Column('tokens_used', sa.Integer(), nullable=False),
        sa.Column('quota', sa.Integer(), nullable=False),
        sa.Column('period_start', sa.DateTime(), nullable=False),
        sa.Column('period_end', sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint('record_id'),
        sa.UniqueConstraint('admin_id', 'period_start', name='uq_elev_admin_period')
    )

    op.create_table('notification_logs',
        sa.Column('log_id', sa.String(length=36), nullable=False),
        sa.Column('recipient_id', sa.String(length=36), nullable=False),
        sa.Column('recipient_contact', sa.String(length=200), nullable=True),
        sa.Column('notification_type', sa.String(length=50), nullable=False),
        sa.Column('channel', sa.Enum('sms', 'email', 'in_app', name='notif_channel_enum'), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('status', sa.Enum('sent', 'failed', 'queued', name='notif_status_enum'), nullable=False),
        sa.Column('sent_at', sa.DateTime(), nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('log_id')
    )

    op.create_table('standby_providers',
        sa.Column('provider_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('driver_name', sa.String(length=120), nullable=False),
        sa.Column('phone_number', sa.String(length=30), nullable=False),
        sa.Column('vehicle_type', sa.Enum('sedan', 'suv', '4x4', 'minibus', 'truck', name='provider_vtype_enum'), nullable=False),
        sa.Column('capacity', sa.Integer(), nullable=False),
        sa.Column('latitude', sa.Float(), nullable=True),
        sa.Column('longitude', sa.Float(), nullable=True),
        sa.Column('reliability_score', sa.Float(), nullable=False),
        sa.Column('is_available', sa.Boolean(), nullable=False),
        sa.Column('current_trip_id', sa.String(length=36), nullable=True),
        sa.Column('trips_completed', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.CheckConstraint('reliability_score >= 0 AND reliability_score <= 1', name='chk_reliability'),
        sa.PrimaryKeyConstraint('provider_id')
    )

    # =========================================================
    # 2. VEHICLES (depends on ministries)
    # =========================================================

    op.create_table('vehicles',
        sa.Column('vehicle_id', sa.String(length=36), nullable=False),
        sa.Column('registration_number', sa.String(length=30), nullable=False),
        sa.Column('vehicle_type', sa.Enum('sedan', 'suv', '4x4', 'minibus', 'truck', name='vehicle_type_enum'), nullable=False),
        sa.Column('fuel_type', sa.Enum('petrol', 'diesel', 'hybrid', 'electric', name='fuel_type_enum'), nullable=False),
        sa.Column('capacity', sa.Integer(), nullable=False),
        sa.Column('current_status', sa.Enum('available', 'on_trip', 'maintenance', name='vehicle_status_enum'), nullable=False),
        sa.Column('readiness_score', sa.Float(), nullable=False),
        sa.Column('odometer_km', sa.Float(), nullable=False),
        sa.Column('last_service_odometer_km', sa.Float(), nullable=False),
        sa.Column('last_service_date', sa.DateTime(), nullable=True),
        sa.Column('manufacture_date', sa.DateTime(), nullable=True),
        sa.Column('location', sa.String(length=120), nullable=True),
        sa.Column('ministry_id', sa.String(length=20), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['ministry_id'], ['ministries.ministry_id']),
        sa.PrimaryKeyConstraint('vehicle_id'),
        sa.UniqueConstraint('registration_number')
    )

    # =========================================================
    # 3. DRIVERS + MAINTENANCE TASKS (depends on vehicles)
    # =========================================================

    op.create_table('drivers',
        sa.Column('driver_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('license_number', sa.String(length=50), nullable=False),
        sa.Column('status', sa.Enum('available', 'on_trip', 'off_duty', 'suspended', name='driver_status_enum'), nullable=False),
        sa.Column('hours_driven_this_period', sa.Float(), nullable=False),
        sa.Column('hours_period_start', sa.DateTime(), nullable=False),
        sa.Column('current_vehicle_id', sa.String(length=36), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['current_vehicle_id'], ['vehicles.vehicle_id']),
        sa.PrimaryKeyConstraint('driver_id'),
        sa.UniqueConstraint('license_number')
    )

    op.create_table('maintenance_tasks',
        sa.Column('task_id', sa.String(length=36), nullable=False),
        sa.Column('vehicle_id', sa.String(length=36), nullable=False),
        sa.Column('maintenance_type', sa.Enum('oil_service', 'major_service', 'safety_inspection', 'tyre_check', 'brake_check', 'scheduled_service', 'driver_hours', 'inspection', 'repair', name='maint_type_enum'), nullable=False),
        sa.Column('status', sa.Enum('not_required', 'upcoming', 'due', 'overdue', 'completed', 'open', 'in_progress', name='maint_status_enum'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['vehicle_id'], ['vehicles.vehicle_id']),
        sa.PrimaryKeyConstraint('task_id')
    )

    # =========================================================
    # 4. MAINTENANCE RECORDS (FIXED DEPENDENCY ISSUE)
    # =========================================================

    op.create_table('maintenance_records',
        sa.Column('record_id', sa.String(length=36), nullable=False),
        sa.Column('task_id', sa.String(length=36), sa.ForeignKey('maintenance_tasks.task_id')),
        sa.Column('vehicle_id', sa.String(length=36), sa.ForeignKey('vehicles.vehicle_id')),
        sa.Column('completed_at', sa.DateTime(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('record_id')
    )

    op.create_table('users',
    sa.Column('user_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('email', sa.String(length=200), nullable=False),
    sa.Column('password_hash', sa.String(length=64), nullable=False),
    sa.Column('role', sa.Enum('employee', 'admin_manager', 'fleet_manager', 'driver', name='user_role_enum'), nullable=False),
    sa.Column('ministry_id', sa.String(length=20), nullable=True),
    sa.Column('driver_id', sa.String(length=36), nullable=True),
    sa.Column('priority_tier', sa.Enum('A', 'B', 'C', name='priority_tier_enum'), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('last_login_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['driver_id'], ['drivers.driver_id'], ),
    sa.ForeignKeyConstraint(['ministry_id'], ['ministries.ministry_id'], ),
    sa.PrimaryKeyConstraint('user_id'),
    sa.UniqueConstraint('email', name='uq_users_email')
    )
    op.create_index('ix_users_email', 'users', ['email'], unique=False)
    op.create_index('ix_users_ministry', 'users', ['ministry_id'], unique=False)
    op.create_index('ix_users_role', 'users', ['role'], unique=False)
    op.create_table('trips',
    sa.Column('trip_id', sa.String(length=36), nullable=False),
    sa.Column('user_id', sa.String(length=36), nullable=False),
    sa.Column('ministry_id', sa.String(length=20), nullable=True),
    sa.Column('pickup_location', sa.String(length=300), nullable=False),
    sa.Column('destination', sa.String(length=300), nullable=False),
    sa.Column('trip_date', sa.DateTime(), nullable=False),
    sa.Column('purpose', sa.Text(), nullable=False),
    sa.Column('passengers', sa.Integer(), nullable=False),
    sa.Column('status', sa.Enum('pending', 'approved', 'rejected', 'allocated', 'ongoing', 'arriving', 'completed', 'cancelled', name='trip_status_enum'), nullable=False),
    sa.Column('approved_by', sa.String(length=36), nullable=True),
    sa.Column('approved_at', sa.DateTime(), nullable=True),
    sa.Column('rejection_reason', sa.Text(), nullable=True),
    sa.Column('assigned_vehicle_id', sa.String(length=36), nullable=True),
    sa.Column('assigned_driver_id', sa.String(length=36), nullable=True),
    sa.Column('allocated_by', sa.String(length=100), nullable=True),
    sa.Column('allocated_at', sa.DateTime(), nullable=True),
    sa.Column('token_id', sa.String(length=36), nullable=True),
    sa.Column('priority_score', sa.Float(), nullable=True),
    sa.Column('terrain_difficulty_score', sa.Float(), nullable=True),
    sa.Column('vehicle_hint', sa.String(length=30), nullable=True),
    sa.Column('distance_km', sa.Float(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('arrived_at', sa.DateTime(), nullable=True),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.Column('start_latitude', sa.Float(), nullable=True),
    sa.Column('start_longitude', sa.Float(), nullable=True),
    sa.Column('end_latitude', sa.Float(), nullable=True),
    sa.Column('end_longitude', sa.Float(), nullable=True),
    sa.Column('gps_points_count', sa.Integer(), nullable=True),
    sa.Column('actual_fuel_litres', sa.Float(), nullable=True),
    sa.Column('fuel_cost_lsl', sa.Float(), nullable=True),
    sa.Column('report_generated', sa.Boolean(), nullable=False),
    sa.Column('report_generated_at', sa.DateTime(), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['approved_by'], ['users.user_id'], ),
    sa.ForeignKeyConstraint(['assigned_driver_id'], ['drivers.driver_id'], ),
    sa.ForeignKeyConstraint(['assigned_vehicle_id'], ['vehicles.vehicle_id'], ),
    sa.ForeignKeyConstraint(['ministry_id'], ['ministries.ministry_id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.user_id'], ),
    sa.PrimaryKeyConstraint('trip_id')
    )
    op.create_index('ix_trips_created', 'trips', ['created_at'], unique=False)
    op.create_index('ix_trips_date', 'trips', ['trip_date'], unique=False)
    op.create_index('ix_trips_driver', 'trips', ['assigned_driver_id'], unique=False)
    op.create_index('ix_trips_ministry', 'trips', ['ministry_id'], unique=False)
    op.create_index('ix_trips_status', 'trips', ['status'], unique=False)
    op.create_index('ix_trips_user', 'trips', ['user_id'], unique=False)
    op.create_index('ix_trips_vehicle', 'trips', ['assigned_vehicle_id'], unique=False)
    op.create_table('billing_records',
    sa.Column('billing_id', sa.String(length=36), nullable=False),
    sa.Column('trip_id', sa.String(length=36), nullable=False),
    sa.Column('ministry_id', sa.String(length=20), nullable=False),
    sa.Column('vehicle_id', sa.String(length=36), nullable=True),
    sa.Column('vehicle_type', sa.String(length=20), nullable=True),
    sa.Column('driver_id', sa.String(length=36), nullable=True),
    sa.Column('category', sa.Enum('government', 'private_provider', name='billing_category_enum'), nullable=False),
    sa.Column('start_km', sa.Float(), nullable=False),
    sa.Column('end_km', sa.Float(), nullable=False),
    sa.Column('distance_km', sa.Float(), nullable=False),
    sa.Column('rate_per_km', sa.Float(), nullable=False),
    sa.Column('trip_cost', sa.Float(), nullable=False),
    sa.Column('provider_id', sa.String(length=36), nullable=True),
    sa.Column('provider_payout', sa.Float(), nullable=True),
    sa.Column('month_year', sa.String(length=10), nullable=False),
    sa.Column('billed_at', sa.DateTime(), nullable=False),
    sa.CheckConstraint('distance_km >= 0', name='chk_billing_distance'),
    sa.CheckConstraint('trip_cost >= 0', name='chk_billing_cost'),
    sa.ForeignKeyConstraint(['ministry_id'], ['ministries.ministry_id'], ),
    sa.ForeignKeyConstraint(['trip_id'], ['trips.trip_id'], ),
    sa.PrimaryKeyConstraint('billing_id'),
    sa.UniqueConstraint('trip_id')
    )
    op.create_index('ix_billing_category', 'billing_records', ['category'], unique=False)
    op.create_index('ix_billing_ministry', 'billing_records', ['ministry_id'], unique=False)
    op.create_index('ix_billing_month', 'billing_records', ['month_year'], unique=False)
    op.create_table('trip_tokens',
    sa.Column('token_id', sa.String(length=36), nullable=False),
    sa.Column('trip_id', sa.String(length=36), nullable=False),
    sa.Column('token_value', sa.String(length=64), nullable=False),
    sa.Column('mode', sa.Enum('qr', 'text', name='token_mode_enum'), nullable=False),
    sa.Column('issued_at', sa.DateTime(), nullable=False),
    sa.Column('expires_at', sa.DateTime(), nullable=False),
    sa.Column('is_used', sa.Boolean(), nullable=False),
    sa.Column('used_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['trip_id'], ['trips.trip_id'], ),
    sa.PrimaryKeyConstraint('token_id'),
    sa.UniqueConstraint('trip_id')
    )
    op.create_index('ix_tokens_active', 'trip_tokens', ['is_used', 'expires_at'], unique=False)
    op.create_index('ix_tokens_trip', 'trip_tokens', ['trip_id'], unique=False)
    op.create_index('ix_tokens_value', 'trip_tokens', ['token_value'], unique=False)
    # ### end Alembic commands ###


def downgrade() -> None:
    """Downgrade schema."""
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index('ix_tokens_value', table_name='trip_tokens')
    op.drop_index('ix_tokens_trip', table_name='trip_tokens')
    op.drop_index('ix_tokens_active', table_name='trip_tokens')
    op.drop_table('trip_tokens')
    op.drop_index('ix_billing_month', table_name='billing_records')
    op.drop_index('ix_billing_ministry', table_name='billing_records')
    op.drop_index('ix_billing_category', table_name='billing_records')
    op.drop_table('billing_records')
    op.drop_index('ix_trips_vehicle', table_name='trips')
    op.drop_index('ix_trips_user', table_name='trips')
    op.drop_index('ix_trips_status', table_name='trips')
    op.drop_index('ix_trips_ministry', table_name='trips')
    op.drop_index('ix_trips_driver', table_name='trips')
    op.drop_index('ix_trips_date', table_name='trips')
    op.drop_index('ix_trips_created', table_name='trips')
    op.drop_table('trips')
    op.drop_index('ix_users_role', table_name='users')
    op.drop_index('ix_users_ministry', table_name='users')
    op.drop_index('ix_users_email', table_name='users')
    op.drop_table('users')
    op.drop_index('ix_maint_vehicle', table_name='maintenance_tasks')
    op.drop_index('ix_maint_type', table_name='maintenance_tasks')
    op.drop_index('ix_maint_open', table_name='maintenance_tasks')
    op.drop_table('maintenance_tasks')
    op.drop_index('ix_drivers_status', table_name='drivers')
    op.drop_table('drivers')
    op.drop_index('ix_vehicles_type', table_name='vehicles')
    op.drop_index('ix_vehicles_status', table_name='vehicles')
    op.drop_table('vehicles')
    op.drop_index('ix_budgets_period', table_name='ministry_budgets')
    op.drop_index('ix_budgets_ministry', table_name='ministry_budgets')
    op.drop_table('ministry_budgets')
    op.drop_index('ix_reports_trip', table_name='trip_reports')
    op.drop_index('ix_reports_generated', table_name='trip_reports')
    op.drop_table('trip_reports')
    op.drop_index('ix_providers_type', table_name='standby_providers')
    op.drop_index('ix_providers_available', table_name='standby_providers')
    op.drop_table('standby_providers')
    op.drop_index('ix_notif_type', table_name='notification_logs')
    op.drop_index('ix_notif_sent_at', table_name='notification_logs')
    op.drop_index('ix_notif_recipient', table_name='notification_logs')
    op.drop_table('notification_logs')
    op.drop_index('ix_ministries_tier', table_name='ministries')
    op.drop_table('ministries')
    op.drop_index('ix_elev_admin', table_name='elevation_tokens')
    op.drop_table('elevation_tokens')
    op.drop_index('ix_audit_entity', table_name='audit_log')
    op.drop_index('ix_audit_created', table_name='audit_log')
    op.drop_index('ix_audit_actor', table_name='audit_log')
    op.drop_index('ix_audit_action', table_name='audit_log')
    op.drop_table('audit_log')
    op.drop_index('ix_ai_type', table_name='ai_predictions')
    op.drop_index('ix_ai_trip', table_name='ai_predictions')
    op.drop_index('ix_ai_created', table_name='ai_predictions')
    op.drop_index('ix_ai_anomaly', table_name='ai_predictions')
    op.drop_table('ai_predictions')
    # ### end Alembic commands ###
