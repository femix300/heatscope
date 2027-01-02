"""add api keys table

Revision ID: 0006
Revises: 0005
Create Date: 2027-01-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("prefix", sa.String(12), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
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
            "char_length(name) BETWEEN 1 AND 120",
            name="ck_api_keys_name_length",
        ),
        sa.CheckConstraint(
            "char_length(prefix) = 12",
            name="ck_api_keys_prefix_length",
        ),
        sa.CheckConstraint(
            "char_length(key_hash) = 64",
            name="ck_api_keys_key_hash_length",
        ),
        sa.UniqueConstraint("prefix", name="uq_api_keys_prefix"),
    )
    op.create_index(
        "ix_api_keys_owner_id_created_at",
        "api_keys",
        ["owner_id", "created_at"],
    )
    op.create_index(
        "ix_api_keys_owner_id_revoked_at_expires_at",
        "api_keys",
        ["owner_id", "revoked_at", "expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_api_keys_owner_id_revoked_at_expires_at", table_name="api_keys")
    op.drop_index("ix_api_keys_owner_id_created_at", table_name="api_keys")
    op.drop_table("api_keys")
