import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import SqlAlchemyUnitOfWork, get_db_session
from app.integrations.weather.cache import RedisWeatherBaselineCache
from app.integrations.weather.factory import build_weather_provider
from app.integrations.weather.provider import DataMode, WeatherDataProvider
from app.modules.analyses.repository import SqlAlchemyAnalysisRepository
from app.modules.analyses.service import AnalysisConfig, AnalysisService, EnqueueAnalysis
from app.modules.areas.repository import SqlAlchemyAreaRepository


def build_analysis_service(
    session: AsyncSession,
    settings: Settings,
    enqueue: EnqueueAnalysis,
) -> AnalysisService:
    """One construction path for the API and the worker, so wiring cannot drift."""
    cache = RedisWeatherBaselineCache(settings)

    def provider_factory(mode: DataMode) -> WeatherDataProvider:
        return build_weather_provider(settings, mode=mode, cache=cache)

    return AnalysisService(
        analyses=SqlAlchemyAnalysisRepository(session),
        areas=SqlAlchemyAreaRepository(session),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        config=AnalysisConfig.from_settings(settings),
        enqueue=enqueue,
        provider_factory=provider_factory,
        close=cache.close,
    )


async def get_analysis_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncIterator[AnalysisService]:
    settings: Settings = request.app.state.settings
    enqueue_override: EnqueueAnalysis | None = getattr(request.app.state, "analysis_enqueue", None)
    if enqueue_override is not None:
        enqueue = enqueue_override
    else:
        celery_app: Any = request.app.state.celery_app

        def enqueue(analysis_id: uuid.UUID) -> None:
            # By name, so the API process never imports the task module.
            celery_app.send_task("analyses.run", args=[str(analysis_id)])

    service = build_analysis_service(session, settings, enqueue)
    try:
        yield service
    finally:
        # Each service owns a Redis cache client; closing it here keeps
        # connections from accumulating per request.
        await service.aclose()


AnalysisServiceDep = Annotated[AnalysisService, Depends(get_analysis_service)]
