from typing import assert_never

import httpx

from app.core.config import Settings, WeatherProviderName
from app.integrations.weather.hybrid import HybridWeatherProvider
from app.integrations.weather.open_meteo import OpenMeteoProvider
from app.integrations.weather.provider import WeatherDataProvider
from app.integrations.weather.synthetic import SyntheticWeatherProvider


def build_weather_provider(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> WeatherDataProvider:
    synthetic = SyntheticWeatherProvider(
        seed=settings.synthetic_data_seed,
        version=settings.synthetic_data_version,
        max_days=settings.analysis_max_date_range_days,
        max_cells=settings.analysis_max_grid_cells,
    )
    if settings.weather_provider is WeatherProviderName.SYNTHETIC:
        return synthetic
    real = OpenMeteoProvider(
        base_url=settings.open_meteo_base_url,
        timeout_seconds=settings.open_meteo_timeout_seconds,
        max_retries=settings.open_meteo_max_retries,
        max_days=settings.analysis_max_date_range_days,
        max_cells=settings.analysis_max_grid_cells,
        transport=transport,
    )
    if settings.weather_provider is WeatherProviderName.OPEN_METEO:
        return real
    if settings.weather_provider is WeatherProviderName.HYBRID:
        return HybridWeatherProvider(
            real=real,
            synthetic=synthetic,
            max_days=settings.analysis_max_date_range_days,
            max_cells=settings.analysis_max_grid_cells,
        )
    assert_never(settings.weather_provider)
