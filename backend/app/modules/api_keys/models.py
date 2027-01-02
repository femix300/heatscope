import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ApiKey(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint(
            "char_length(name) BETWEEN 1 AND 120",
            name="ck_api_keys_name_length",
        ),
        CheckConstraint(
            "char_length(prefix) = 12",
            name="ck_api_keys_prefix_length",
        ),
        # Only the SHA-256 hex digest is stored; the raw key exists once,
        # in the creation response, and nowhere else.
        CheckConstraint(
            "char_length(key_hash) = 64",
            name="ck_api_keys_key_hash_length",
        ),
        UniqueConstraint("prefix", name="uq_api_keys_prefix"),
        Index("ix_api_keys_owner_id_created_at", "owner_id", "created_at"),
        Index(
            "ix_api_keys_owner_id_revoked_at_expires_at",
            "owner_id",
            "revoked_at",
            "expires_at",
        ),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(120))
    # Public lookup segment of the raw key; safe to show in listings so a
    # user can tell which key a client is presenting.
    prefix: Mapped[str] = mapped_column(String(12))
    key_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
