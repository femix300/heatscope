import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MonitoringMetric(StrEnum):
    MEAN_TEMPERATURE = "mean_temperature"
    MAX_TEMPERATURE = "max_temperature"
    MIN_TEMPERATURE = "min_temperature"


class ComparisonOperator(StrEnum):
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"


class MonitoringRule(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "monitoring_rules"
    __table_args__ = (
        CheckConstraint(
            "metric IN ('mean_temperature', 'max_temperature', 'min_temperature')",
            name="ck_monitoring_rules_metric",
        ),
        CheckConstraint(
            "operator IN ('gt', 'gte', 'lt', 'lte')",
            name="ck_monitoring_rules_operator",
        ),
        CheckConstraint(
            "data_mode IN ('real', 'synthetic', 'hybrid')",
            name="ck_monitoring_rules_data_mode",
        ),
        CheckConstraint(
            "threshold_celsius BETWEEN -20 AND 60",
            name="ck_monitoring_rules_threshold",
        ),
        CheckConstraint(
            "window_days BETWEEN 1 AND 31",
            name="ck_monitoring_rules_window_days",
        ),
        CheckConstraint(
            "resolution_meters BETWEEN 100 AND 1000",
            name="ck_monitoring_rules_resolution",
        ),
        CheckConstraint(
            "cooldown_minutes BETWEEN 0 AND 10080",
            name="ck_monitoring_rules_cooldown",
        ),
        CheckConstraint(
            "last_window_start IS NULL OR last_window_end IS NULL "
            "OR last_window_end >= last_window_start",
            name="ck_monitoring_rules_last_window",
        ),
        Index("ix_monitoring_rules_owner_id_created_at", "owner_id", "created_at"),
        Index("ix_monitoring_rules_owner_id_name_id", "owner_id", "name", "id"),
        Index("ix_monitoring_rules_owner_id_is_active", "owner_id", "is_active"),
        Index("ix_monitoring_rules_area_id", "area_id"),
        Index(
            "ix_monitoring_rules_active_evaluation",
            "is_active",
            "last_evaluated_at",
            "created_at",
            "id",
        ),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    # A rule has no meaning without its area, and cascading keeps scheduled
    # evaluation from ever loading a rule whose area is gone.
    area_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("areas.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(120))
    metric: Mapped[str] = mapped_column(String(32))
    operator: Mapped[str] = mapped_column(String(8))
    threshold_celsius: Mapped[float] = mapped_column(Float)
    window_days: Mapped[int] = mapped_column(Integer)
    data_mode: Mapped[str] = mapped_column(String(16))
    resolution_meters: Mapped[int] = mapped_column(Integer)
    cooldown_minutes: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_observed_value_celsius: Mapped[float | None] = mapped_column(Float)
    last_window_start: Mapped[date | None] = mapped_column(Date)
    last_window_end: Mapped[date | None] = mapped_column(Date)
    last_condition_met: Mapped[bool | None] = mapped_column(Boolean)
    last_alert_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Alert(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(
            "metric IN ('mean_temperature', 'max_temperature', 'min_temperature')",
            name="ck_alerts_metric",
        ),
        CheckConstraint(
            "operator IN ('gt', 'gte', 'lt', 'lte')",
            name="ck_alerts_operator",
        ),
        CheckConstraint(
            "data_mode IN ('real', 'synthetic', 'hybrid')",
            name="ck_alerts_data_mode",
        ),
        CheckConstraint(
            "threshold_celsius BETWEEN -20 AND 60",
            name="ck_alerts_threshold",
        ),
        CheckConstraint("window_end >= window_start", name="ck_alerts_window"),
        CheckConstraint(
            "resolution_meters BETWEEN 100 AND 1000",
            name="ck_alerts_resolution",
        ),
        CheckConstraint(
            "(is_read AND read_at IS NOT NULL) OR (NOT is_read AND read_at IS NULL)",
            name="ck_alerts_read_state",
        ),
        # Deduplication is a database identity, not application hope: the
        # condition snapshot columns are part of it so editing a rule's
        # threshold is a different condition for the same window.
        UniqueConstraint(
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
        Index("ix_alerts_owner_id_is_read_created_at", "owner_id", "is_read", "created_at"),
        Index("ix_alerts_rule_id_created_at", "rule_id", "created_at"),
        Index("ix_alerts_area_id", "area_id"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("monitoring_rules.id", ondelete="CASCADE")
    )
    area_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("areas.id", ondelete="CASCADE")
    )
    metric: Mapped[str] = mapped_column(String(32))
    operator: Mapped[str] = mapped_column(String(8))
    threshold_celsius: Mapped[float] = mapped_column(Float)
    observed_value_celsius: Mapped[float] = mapped_column(Float)
    window_start: Mapped[date] = mapped_column(Date)
    window_end: Mapped[date] = mapped_column(Date)
    data_mode: Mapped[str] = mapped_column(String(16))
    resolution_meters: Mapped[int] = mapped_column(Integer)
    contains_synthetic: Mapped[bool] = mapped_column(Boolean)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB)
    message: Mapped[str] = mapped_column(String(500))
    is_read: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
