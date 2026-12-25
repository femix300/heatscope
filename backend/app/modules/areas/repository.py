import uuid
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.areas.models import Area

SORT_FIELDS = frozenset({"createdAt", "-createdAt", "name", "-name"})


class AreaRepository(Protocol):
    async def create(self, area: Area) -> Area: ...
    async def get_by_id_for_owner(self, area_id: uuid.UUID, owner_id: uuid.UUID) -> Area | None: ...
    async def list_for_owner(
        self, owner_id: uuid.UUID, offset: int, limit: int, sort: str
    ) -> tuple[list[Area], int]: ...
    async def update(self, area: Area) -> Area: ...
    async def delete(self, area: Area) -> None: ...


class SqlAlchemyAreaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, area: Area) -> Area:
        self._session.add(area)
        await self._session.flush()
        await self._session.refresh(area)
        return area

    async def get_by_id_for_owner(self, area_id: uuid.UUID, owner_id: uuid.UUID) -> Area | None:
        result = await self._session.execute(
            select(Area).where(Area.id == area_id, Area.owner_id == owner_id)
        )
        return result.scalar_one_or_none()

    async def list_for_owner(
        self, owner_id: uuid.UUID, offset: int, limit: int, sort: str
    ) -> tuple[list[Area], int]:
        total = await self._session.scalar(
            select(func.count()).select_from(Area).where(Area.owner_id == owner_id)
        )
        query = select(Area).where(Area.owner_id == owner_id)
        if sort == "createdAt":
            query = query.order_by(Area.__table__.c.created_at.asc(), Area.id.asc())
        elif sort == "name":
            query = query.order_by(Area.name.asc(), Area.id.asc())
        elif sort == "-name":
            query = query.order_by(Area.name.desc(), Area.id.desc())
        else:
            query = query.order_by(Area.__table__.c.created_at.desc(), Area.id.desc())
        result = await self._session.execute(query.offset(offset).limit(limit))
        return list(result.scalars().all()), int(total or 0)

    async def update(self, area: Area) -> Area:
        await self._session.flush()
        await self._session.refresh(area)
        return area

    async def delete(self, area: Area) -> None:
        await self._session.delete(area)
        await self._session.flush()
