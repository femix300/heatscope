import uuid

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID as PostgresUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Area(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "areas"
    __table_args__ = (
        CheckConstraint("area_km2 > 0", name="ck_areas_area_km2_positive"),
        Index("ix_areas_owner_id", "owner_id"),
        # GeoAlchemy2 creates the GiST index on the geometry column.
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        PostgresUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(120))
    geometry: Mapped[WKBElement] = mapped_column(Geometry("POLYGON", srid=4326))
    area_km2: Mapped[float] = mapped_column(Float)
