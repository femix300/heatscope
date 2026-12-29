"""add analysis fencing token, scheduling columns, and area snapshot

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "analyses",
        sa.Column("attempt_token", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "analyses",
        sa.Column(
            "queued_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
    )
    # Existing queued rows have been waiting since creation; backfill from
    # created_at so the sweeper sees their real age, then pin NOT NULL.
    op.execute("UPDATE analyses SET queued_at = created_at WHERE queued_at IS NULL")
    op.alter_column("analyses", "queued_at", nullable=False)
    op.add_column(
        "analyses",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "analyses",
        sa.Column("area_geometry", postgresql.JSONB(), nullable=True),
    )
    # Provenance and statistics are written only by the completing
    # transition, so they exist exactly on succeeded rows.
    op.create_check_constraint(
        "ck_analyses_terminal_payload",
        "analyses",
        "(status = 'succeeded') = (provenance IS NOT NULL AND statistics IS NOT NULL)",
    )
    op.create_index("ix_analyses_status_heartbeat_at", "analyses", ["status", "heartbeat_at"])
    op.create_index("ix_analyses_status_queued_at", "analyses", ["status", "queued_at"])
    # Redundant: the (analysis_id, cell_index) unique index already serves
    # analysis_id lookups.
    op.drop_index("ix_analysis_cells_analysis_id", table_name="analysis_cells")


def downgrade() -> None:
    op.create_index("ix_analysis_cells_analysis_id", "analysis_cells", ["analysis_id"])
    op.drop_index("ix_analyses_status_queued_at", table_name="analyses")
    op.drop_index("ix_analyses_status_heartbeat_at", table_name="analyses")
    op.drop_constraint("ck_analyses_terminal_payload", "analyses", type_="check")
    op.drop_column("analyses", "area_geometry")
    op.drop_column("analyses", "next_attempt_at")
    op.drop_column("analyses", "queued_at")
    op.drop_column("analyses", "attempt_token")
