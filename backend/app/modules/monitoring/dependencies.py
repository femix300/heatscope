from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import SqlAlchemyUnitOfWork, get_db_session
from app.integrations.weather.cache import RedisWeatherBaselineCache
from app.integrations.weather.factory import build_weather_provider
from app.integrations.weather.provider import DataMode, WeatherDataProvider
from app.modules.areas.repository import SqlAlchemyAreaRepository
from app.modules.monitoring.repository import SqlAlchemyMonitoringRepository
from app.modules.monitoring.service import MonitoringConfig, MonitoringService


def build_monitoring_service(session: AsyncSession, settings: Settings) -> MonitoringService:
    """One construction path for the API and the worker, so wiring cannot drift."""
    cache = RedisWeatherBaselineCache(settings)

    def provider_factory(mode: DataMode) -> WeatherDataProvider:
        return build_weather_provider(settings, mode=mode, cache=cache)

    return MonitoringService(
        monitoring=SqlAlchemyMonitoringRepository(session),
        areas=SqlAlchemyAreaRepository(session),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        config=MonitoringConfig.from_settings(settings),
        provider_factory=provider_factory,
        close=cache.close,
    )


async def get_monitoring_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AsyncIterator[MonitoringService]:
    settings: Settings = request.app.state.settings
    service = build_monitoring_service(session, settings)
    try:
        yield service
    finally:
        await service.aclose()


MonitoringServiceDep = Annotated[MonitoringService, Depends(get_monitoring_service)]
