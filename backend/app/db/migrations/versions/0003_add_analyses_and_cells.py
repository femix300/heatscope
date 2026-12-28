"""add analyses and analysis cells tables

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analyses",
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
        sa.Column("status", sa.String(16), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("stage", sa.String(16), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("data_mode", sa.String(16), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("resolution_meters", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(255), nullable=True),
        sa.Column("payload_hash", sa.String(64), nullable=True),
        sa.Column("retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.String(500), nullable=True),
        sa.Column("provenance", postgresql.JSONB(), nullable=True),
        sa.Column("statistics", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('queued', 'running', 'succeeded', 'failed')",
            name="ck_analyses_status",
        ),
        sa.CheckConstraint(
            "stage IN ('queued', 'gridding', 'fetching', 'classifying', "
            "'persisting', 'completed', 'failed')",
            name="ck_analyses_stage",
        ),
        sa.CheckConstraint(
            "data_mode IN ('real', 'synthetic', 'hybrid')", name="ck_analyses_data_mode"
        ),
        sa.CheckConstraint("end_date >= start_date", name="ck_analyses_date_range"),
        sa.CheckConstraint("resolution_meters BETWEEN 100 AND 1000", name="ck_analyses_resolution"),
        sa.CheckConstraint("retry_count >= 0", name="ck_analyses_retry_count"),
    )
    op.create_index("ix_analyses_owner_id_created_at", "analyses", ["owner_id", "created_at"])
    op.create_index("ix_analyses_area_id", "analyses", ["area_id"])
    op.create_index("ix_analyses_status_created_at", "analyses", ["status", "created_at"])
    op.create_index(
        "uq_analyses_owner_idempotency_key",
        "analyses",
        ["owner_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "analysis_cells",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "analysis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("analyses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("cell_index", sa.Integer(), nullable=False),
        sa.Column("grid_row", sa.Integer(), nullable=False),
        sa.Column("grid_column", sa.Integer(), nullable=False),
        sa.Column("geometry", Geometry("MULTIPOLYGON", srid=4326), nullable=False),
        sa.Column("center", Geometry("POINT", srid=4326), nullable=False),
        sa.Column("mean_celsius", sa.Float(), nullable=False),
        sa.Column("min_celsius", sa.Float(), nullable=False),
        sa.Column("max_celsius", sa.Float(), nullable=False),
        sa.Column("heat_band", sa.String(16), nullable=False),
        sa.Column("area_km2", sa.Float(), nullable=False),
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
            "heat_band IN ('low', 'moderate', 'high', 'very_high')",
            name="ck_analysis_cells_heat_band",
        ),
        sa.CheckConstraint("area_km2 > 0", name="ck_analysis_cells_area_km2_positive"),
        sa.CheckConstraint(
            "min_celsius <= mean_celsius AND mean_celsius <= max_celsius",
            name="ck_analysis_cells_temperature_order",
        ),
        sa.UniqueConstraint("analysis_id", "cell_index", name="uq_analysis_cells_index"),
    )
    op.create_index("ix_analysis_cells_analysis_id", "analysis_cells", ["analysis_id"])
    # GeoAlchemy2 creates the GiST indexes on the geometry columns.


def downgrade() -> None:
    op.drop_index("ix_analysis_cells_analysis_id", table_name="analysis_cells")
    op.drop_table("analysis_cells")
    op.drop_index("uq_analyses_owner_idempotency_key", table_name="analyses")
    op.drop_index("ix_analyses_status_created_at", table_name="analyses")
    op.drop_index("ix_analyses_area_id", table_name="analyses")
    op.drop_index("ix_analyses_owner_id_created_at", table_name="analyses")
    op.drop_table("analyses")
