import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import mapping
from sqlalchemy.orm.exc import StaleDataError

from app.core.errors import ErrorDetail, NotFoundError, ValidationAppError
from app.core.logging import get_logger
from app.core.pagination import PaginationParams
from app.db.session import UnitOfWork
from app.geospatial.geometry import validate_polygon
from app.modules.areas.models import Area
from app.modules.areas.repository import SORT_FIELDS, AreaRepository

logger = get_logger("app.areas")


@dataclass(frozen=True)
class AreaResult:
    id: uuid.UUID
    name: str
    geometry: dict[str, Any]
    area_km2: float
    created_at: datetime
    updated_at: datetime


def _to_result(area: Area) -> AreaResult:
    return AreaResult(
        id=area.id,
        name=area.name,
        geometry=dict(mapping(to_shape(area.geometry))),
        area_km2=round(area.area_km2, 4),
        created_at=area.created_at,
        updated_at=area.updated_at,
    )


class AreaService:
    def __init__(
        self,
        areas: AreaRepository,
        unit_of_work: UnitOfWork,
        max_vertices: int,
        max_area_km2: float,
    ) -> None:
        self._areas = areas
        self._uow = unit_of_work
        self._max_vertices = max_vertices
        self._max_area_km2 = max_area_km2

    async def create_area(
        self, owner_id: uuid.UUID, name: str, geometry: dict[str, Any]
    ) -> AreaResult:
        validated = validate_polygon(geometry, self._max_vertices, self._max_area_km2)
        area = await self._areas.create(
            Area(
                id=uuid.uuid4(),
                owner_id=owner_id,
                name=name,
                geometry=from_shape(validated.polygon, srid=4326),
                area_km2=validated.area_km2,
            )
        )
        await self._uow.commit()
        logger.info(
            "area_created",
            extra={
                "event": "area_created",
                "area_id": str(area.id),
                "owner_id": str(owner_id),
            },
        )
        return _to_result(area)

    async def list_areas(
        self, owner_id: uuid.UUID, pagination: PaginationParams, sort: str
    ) -> tuple[list[AreaResult], int]:
        if sort not in SORT_FIELDS:
            raise ValidationAppError(
                details=[
                    ErrorDetail(
                        field="sort",
                        issue=f"sort must be one of: {', '.join(sorted(SORT_FIELDS))}.",
                    )
                ]
            )
        areas, total = await self._areas.list_for_owner(
            owner_id, pagination.offset, pagination.limit, sort
        )
        return [_to_result(area) for area in areas], total

    async def get_area(self, owner_id: uuid.UUID, area_id: uuid.UUID) -> AreaResult:
        return _to_result(await self._get_owned(owner_id, area_id))

    async def update_area(
        self,
        owner_id: uuid.UUID,
        area_id: uuid.UUID,
        name: str | None,
        geometry: dict[str, Any] | None,
    ) -> AreaResult:
        area = await self._get_owned(owner_id, area_id)
        if name is not None:
            area.name = name
        if geometry is not None:
            validated = validate_polygon(geometry, self._max_vertices, self._max_area_km2)
            area.geometry = from_shape(validated.polygon, srid=4326)
            area.area_km2 = validated.area_km2
        try:
            updated = await self._areas.update(area)
            await self._uow.commit()
        except StaleDataError as error:
            # A concurrent delete leaves the flush matching zero rows; the
            # area is gone, which is the documented 404, not a 500.
            await self._uow.rollback()
            raise NotFoundError("Area was not found.") from error
        return _to_result(updated)

    async def delete_area(self, owner_id: uuid.UUID, area_id: uuid.UUID) -> None:
        area = await self._get_owned(owner_id, area_id)
        try:
            await self._areas.delete(area)
            await self._uow.commit()
        except StaleDataError as error:
            await self._uow.rollback()
            raise NotFoundError("Area was not found.") from error

    async def _get_owned(self, owner_id: uuid.UUID, area_id: uuid.UUID) -> Area:
        # Ownership is part of the query, so another user's area reads as missing.
        area = await self._areas.get_by_id_for_owner(area_id, owner_id)
        if area is None:
            raise NotFoundError("Area was not found.")
        return area
