from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SqlAlchemyUnitOfWork, get_db_session
from app.modules.areas.repository import SqlAlchemyAreaRepository
from app.modules.areas.service import AreaService


def get_area_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AreaService:
    settings = request.app.state.settings
    return AreaService(
        areas=SqlAlchemyAreaRepository(session),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        max_vertices=settings.analysis_max_polygon_vertices,
        max_area_km2=settings.analysis_max_area_km2,
    )


AreaServiceDep = Annotated[AreaService, Depends(get_area_service)]
