"""add monitoring rules and alerts tables

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-31
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "monitoring_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "area_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("areas.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("metric", sa.String(32), nullable=False),
        sa.Column("operator", sa.String(8), nullable=False),
        sa.Column("threshold_celsius", sa.Float(), nullable=False),
        sa.Column("window_days", sa.Integer(), nullable=False),
        sa.Column("data_mode", sa.String(16), nullable=False),
        sa.Column("resolution_meters", sa.Integer(), nullable=False),
        sa.Column("cooldown_minutes", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_observed_value_celsius", sa.Float(), nullable=True),
        sa.Column("last_window_start", sa.Date(), nullable=True),
        sa.Column("last_window_end", sa.Date(), nullable=True),
        sa.Column("last_condition_met", sa.Boolean(), nullable=True),
        sa.Column("last_alert_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "metric IN ('mean_temperature', 'max_temperature', 'min_temperature')",
            name="ck_monitoring_rules_metric",
        ),
        sa.CheckConstraint(
            "operator IN ('gt', 'gte', 'lt', 'lte')",
            name="ck_monitoring_rules_operator",
        ),
        sa.CheckConstraint(
            "data_mode IN ('real', 'synthetic', 'hybrid')",
            name="ck_monitoring_rules_data_mode",
        ),
        sa.CheckConstraint(
            "threshold_celsius BETWEEN -20 AND 60",
            name="ck_monitoring_rules_threshold",
        ),
        sa.CheckConstraint(
            "window_days BETWEEN 1 AND 31",
            name="ck_monitoring_rules_window_days",
        ),
        sa.CheckConstraint(
            "resolution_meters BETWEEN 100 AND 1000",
            name="ck_monitoring_rules_resolution",
        ),
        sa.CheckConstraint(
            "cooldown_minutes BETWEEN 0 AND 10080",
            name="ck_monitoring_rules_cooldown",
        ),
        sa.CheckConstraint(
            "last_window_start IS NULL OR last_window_end IS NULL "
            "OR last_window_end >= last_window_start",
            name="ck_monitoring_rules_last_window",
        ),
    )
    op.create_index(
        "ix_monitoring_rules_owner_id_created_at",
        "monitoring_rules",
        ["owner_id", "created_at"],
    )
    op.create_index(
        "ix_monitoring_rules_owner_id_is_active",
        "monitoring_rules",
        ["owner_id", "is_active"],
    )
    op.create_index(
        "ix_monitoring_rules_owner_id_name_id",
        "monitoring_rules",
        ["owner_id", "name", "id"],
    )
    op.create_index("ix_monitoring_rules_area_id", "monitoring_rules", ["area_id"])
    op.create_index(
        "ix_monitoring_rules_active_evaluation",
        "monitoring_rules",
        ["is_active", "last_evaluated_at", "created_at", "id"],
    )

    op.create_table(
        "alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("monitoring_rules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "area_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("areas.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("metric", sa.String(32), nullable=False),
        sa.Column("operator", sa.String(8), nullable=False),
        sa.Column("threshold_celsius", sa.Float(), nullable=False),
        sa.Column("observed_value_celsius", sa.Float(), nullable=False),
        sa.Column("window_start", sa.Date(), nullable=False),
        sa.Column("window_end", sa.Date(), nullable=False),
        sa.Column("data_mode", sa.String(16), nullable=False),
        sa.Column("resolution_meters", sa.Integer(), nullable=False),
        sa.Column("contains_synthetic", sa.Boolean(), nullable=False),
        sa.Column("provenance", postgresql.JSONB(), nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column("is_read", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "metric IN ('mean_temperature', 'max_temperature', 'min_temperature')",
            name="ck_alerts_metric",
        ),
        sa.CheckConstraint(
            "operator IN ('gt', 'gte', 'lt', 'lte')",
            name="ck_alerts_operator",
        ),
        sa.CheckConstraint(
            "data_mode IN ('real', 'synthetic', 'hybrid')",
            name="ck_alerts_data_mode",
        ),
        sa.CheckConstraint(
            "threshold_celsius BETWEEN -20 AND 60",
            name="ck_alerts_threshold",
        ),
        sa.CheckConstraint("window_end >= window_start", name="ck_alerts_window"),
        sa.CheckConstraint(
            "resolution_meters BETWEEN 100 AND 1000",
            name="ck_alerts_resolution",
        ),
        sa.CheckConstraint(
            "(is_read AND read_at IS NOT NULL) OR (NOT is_read AND read_at IS NULL)",
            name="ck_alerts_read_state",
        ),
        sa.UniqueConstraint(
            "rule_id",
            "area_id",
            "window_start",
            "window_end",
            "metric",
            "operator",
            "threshold_celsius",
            "data_mode",
            "resolution_meters",
            name="uq_alerts_rule_window_condition",
        ),
    )
    op.create_index(
        "ix_alerts_owner_id_is_read_created_at",
        "alerts",
        ["owner_id", "is_read", "created_at"],
    )
    op.create_index("ix_alerts_rule_id_created_at", "alerts", ["rule_id", "created_at"])
    op.create_index("ix_alerts_area_id", "alerts", ["area_id"])


def downgrade() -> None:
    op.drop_index("ix_alerts_area_id", table_name="alerts")
    op.drop_index("ix_alerts_rule_id_created_at", table_name="alerts")
    op.drop_index("ix_alerts_owner_id_is_read_created_at", table_name="alerts")
    op.drop_table("alerts")
    op.drop_index("ix_monitoring_rules_active_evaluation", table_name="monitoring_rules")
    op.drop_index("ix_monitoring_rules_area_id", table_name="monitoring_rules")
    op.drop_index("ix_monitoring_rules_owner_id_name_id", table_name="monitoring_rules")
    op.drop_index("ix_monitoring_rules_owner_id_is_active", table_name="monitoring_rules")
    op.drop_index("ix_monitoring_rules_owner_id_created_at", table_name="monitoring_rules")
    op.drop_table("monitoring_rules")
