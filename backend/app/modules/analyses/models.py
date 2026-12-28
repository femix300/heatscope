import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import (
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


class AnalysisStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AnalysisStage(StrEnum):
    # A stage name, not a percentage: the pipeline has discrete steps and a
    # number would claim precision the worker does not have.
    QUEUED = "queued"
    GRIDDING = "gridding"
    FETCHING = "fetching"
    CLASSIFYING = "classifying"
    PERSISTING = "persisting"
    COMPLETED = "completed"
    FAILED = "failed"


class Analysis(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "analyses"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_analyses_status",
        ),
        CheckConstraint(
            "stage IN ('queued', 'gridding', 'fetching', 'classifying', "
            "'persisting', 'completed', 'failed')",
            name="ck_analyses_stage",
        ),
        CheckConstraint(
            "data_mode IN ('real', 'synthetic', 'hybrid')", name="ck_analyses_data_mode"
        ),
        CheckConstraint("end_date >= start_date", name="ck_analyses_date_range"),
        CheckConstraint("resolution_meters BETWEEN 100 AND 1000", name="ck_analyses_resolution"),
        CheckConstraint("retry_count >= 0", name="ck_analyses_retry_count"),
        # Provenance and statistics are written only by the completing
        # transition, so they exist exactly on succeeded rows.
        CheckConstraint(
            "(status = 'succeeded') = (provenance IS NOT NULL AND statistics IS NOT NULL)",
            name="ck_analyses_terminal_payload",
        ),
        Index("ix_analyses_owner_id_created_at", "owner_id", "created_at"),
        Index("ix_analyses_area_id", "area_id"),
        Index("ix_analyses_status_created_at", "status", "created_at"),
        Index("ix_analyses_status_heartbeat_at", "status", "heartbeat_at"),
        Index("ix_analyses_status_queued_at", "status", "queued_at"),
        # Partial: analyses without a key must not collide with each other.
        Index(
            "uq_analyses_owner_idempotency_key",
            "owner_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    area_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("areas.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), server_default=text("'queued'"))
    stage: Mapped[str] = mapped_column(String(16), server_default=text("'queued'"))
    data_mode: Mapped[str] = mapped_column(String(16))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    resolution_meters: Mapped[int] = mapped_column(Integer)
    idempotency_key: Mapped[str | None] = mapped_column(String(255))
    payload_hash: Mapped[str | None] = mapped_column(String(64))
    retry_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(String(500))
    # Provenance and statistics are read back exactly as written and never
    # filtered on, so JSONB fits; cells are rows because they are spatial.
    provenance: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    statistics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Fencing token for the current attempt: a worker that lost its claim
    # to the sweeper cannot transition a row a newer attempt owns.
    attempt_token: Mapped[uuid.UUID | None] = mapped_column(PostgresUUID(as_uuid=True))
    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Snapshot of the area polygon at submission, so editing the area does
    # not change what a queued analysis measures. Null on pre-snapshot rows.
    area_geometry: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AnalysisCell(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "analysis_cells"
    __table_args__ = (
        CheckConstraint(
            "heat_band IN ('low', 'moderate', 'high', 'very_high')",
            name="ck_analysis_cells_heat_band",
        ),
        CheckConstraint("area_km2 > 0", name="ck_analysis_cells_area_km2_positive"),
        CheckConstraint(
            "min_celsius <= mean_celsius AND mean_celsius <= max_celsius",
            name="ck_analysis_cells_temperature_order",
        ),
        UniqueConstraint("analysis_id", "cell_index", name="uq_analysis_cells_index"),
        # The unique constraint's index already serves analysis_id lookups.
        # GeoAlchemy2 creates the GiST indexes on the geometry columns.
    )

    analysis_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("analyses.id", ondelete="CASCADE")
    )
    cell_index: Mapped[int] = mapped_column(Integer)
    grid_row: Mapped[int] = mapped_column(Integer)
    grid_column: Mapped[int] = mapped_column(Integer)
    # Clipped cells can be MultiPolygon (a hole or concave edge can split a
    # square), so the column type must admit both shapes from the start.
    geometry: Mapped[WKBElement] = mapped_column(Geometry("MULTIPOLYGON", srid=4326))
    center: Mapped[WKBElement] = mapped_column(Geometry("POINT", srid=4326))
    mean_celsius: Mapped[float] = mapped_column(Float)
    min_celsius: Mapped[float] = mapped_column(Float)
    max_celsius: Mapped[float] = mapped_column(Float)
    heat_band: Mapped[str] = mapped_column(String(16))
    area_km2: Mapped[float] = mapped_column(Float)
