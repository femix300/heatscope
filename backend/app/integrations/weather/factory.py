from typing import assert_never

import httpx

from app.core.config import Settings, WeatherProviderName
from app.integrations.weather.cache import WeatherBaselineCache
from app.integrations.weather.hybrid import HybridWeatherProvider
from app.integrations.weather.open_meteo import OpenMeteoProvider
from app.integrations.weather.provider import DataMode, WeatherDataProvider
from app.integrations.weather.synthetic import SyntheticWeatherProvider

_MODE_TO_PROVIDER = {
    DataMode.REAL: WeatherProviderName.OPEN_METEO,
    DataMode.SYNTHETIC: WeatherProviderName.SYNTHETIC,
    DataMode.HYBRID: WeatherProviderName.HYBRID,
}


def build_weather_provider(
    settings: Settings,
    *,
    mode: DataMode | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    cache: WeatherBaselineCache | None = None,
) -> WeatherDataProvider:
    # An analysis records the mode it was submitted with; the configured
    # provider is only the default for submissions that do not choose one.
    provider_name = _MODE_TO_PROVIDER[mode] if mode is not None else settings.weather_provider
    synthetic = SyntheticWeatherProvider(
        seed=settings.synthetic_data_seed,
        version=settings.synthetic_data_version,
        max_days=settings.analysis_max_date_range_days,
        max_cells=settings.analysis_max_grid_cells,
    )
    if provider_name is WeatherProviderName.SYNTHETIC:
        return synthetic
    real = OpenMeteoProvider(
        base_url=settings.open_meteo_base_url,
        timeout_seconds=settings.open_meteo_timeout_seconds,
        max_retries=settings.open_meteo_max_retries,
        max_days=settings.analysis_max_date_range_days,
        max_cells=settings.analysis_max_grid_cells,
        transport=transport,
        cache=cache,
    )
    if provider_name is WeatherProviderName.OPEN_METEO:
        return real
    if provider_name is WeatherProviderName.HYBRID:
        return HybridWeatherProvider(
            real=real,
            synthetic=synthetic,
            max_days=settings.analysis_max_date_range_days,
            max_cells=settings.analysis_max_grid_cells,
        )
    assert_never(provider_name)
