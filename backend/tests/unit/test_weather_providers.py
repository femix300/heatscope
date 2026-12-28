from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from app.core.errors import (
    InvalidDateRangeError,
    LimitExceededError,
    ProviderUnavailableError,
)
from app.integrations.weather.hybrid import HybridWeatherProvider
from app.integrations.weather.open_meteo import OpenMeteoProvider
from app.integrations.weather.provider import CellRef, DataMode, WeatherRequest
from app.integrations.weather.synthetic import SyntheticWeatherProvider

FIXED_NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
CELLS = (
    CellRef(index=0, longitude=3.39, latitude=6.45),
    CellRef(index=1, longitude=3.395, latitude=6.455),
)
REQUEST = WeatherRequest(cells=CELLS, start_date=date(2026, 12, 1), end_date=date(2026, 12, 3))


def fixed_clock() -> datetime:
    return FIXED_NOW


def synthetic(seed: int = 42, version: int = 1) -> SyntheticWeatherProvider:
    return SyntheticWeatherProvider(seed=seed, version=version, clock=fixed_clock)


def archive_payload(temperatures: list[float], *, days: int = 3) -> dict[str, object]:
    # Full hourly series for the requested window; the pattern repeats so
    # mean/min/max stay the values the test named.
    hours = days * 24
    start = datetime(2026, 12, 1, tzinfo=UTC)
    return {
        "hourly_units": {"time": "iso8601", "temperature_2m": "\u00b0C"},
        "hourly": {
            "time": [
                (start + timedelta(hours=hour)).strftime("%Y-%m-%dT%H:%M") for hour in range(hours)
            ],
            "temperature_2m": [temperatures[hour % len(temperatures)] for hour in range(hours)],
        },
    }


def open_meteo(
    handler: httpx.MockTransport,
    *,
    max_retries: int = 3,
    sleeps: list[float] | None = None,
) -> OpenMeteoProvider:
    async def record_sleep(seconds: float) -> None:
        if sleeps is not None:
            sleeps.append(seconds)

    return OpenMeteoProvider(
        base_url="https://archive-api.open-meteo.com",
        timeout_seconds=5,
        max_retries=max_retries,
        transport=handler,
        clock=fixed_clock,
        sleep=record_sleep,
    )


async def test_synthetic_is_deterministic_and_labelled() -> None:
    first = await synthetic().fetch_cell_temperatures(REQUEST)
    second = await synthetic().fetch_cell_temperatures(REQUEST)
    assert first == second
    assert repr(first) == repr(second)
    for cell in first:
        assert cell.provenance.data_mode is DataMode.SYNTHETIC
        assert cell.provenance.contains_synthetic is True
        assert cell.provenance.synthetic_seed == 42
        assert cell.provenance.synthetic_version == 1
        assert cell.provenance.dataset == "heatscope-synthetic-v1"
        assert cell.summary.observation_count == 72
        assert cell.summary.min_celsius <= cell.summary.mean_celsius <= cell.summary.max_celsius


async def test_synthetic_seed_and_version_change_output() -> None:
    baseline = await synthetic().fetch_cell_temperatures(REQUEST)
    other_seed = await synthetic(seed=7).fetch_cell_temperatures(REQUEST)
    other_version = await synthetic(version=2).fetch_cell_temperatures(REQUEST)
    assert [c.summary.mean_celsius for c in baseline] != [
        c.summary.mean_celsius for c in other_seed
    ]
    assert [c.summary.mean_celsius for c in baseline] != [
        c.summary.mean_celsius for c in other_version
    ]


async def test_request_validation_rejects_bad_ranges_and_cell_counts() -> None:
    provider = synthetic()
    with pytest.raises(InvalidDateRangeError):
        await provider.fetch_cell_temperatures(
            WeatherRequest(cells=CELLS, start_date=date(2026, 12, 3), end_date=date(2026, 12, 1))
        )
    with pytest.raises(InvalidDateRangeError):
        await provider.fetch_cell_temperatures(
            WeatherRequest(cells=CELLS, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
        )
    too_many = tuple(CellRef(index=i, longitude=3.39, latitude=6.45) for i in range(10_001))
    with pytest.raises(LimitExceededError):
        await provider.fetch_cell_temperatures(
            WeatherRequest(cells=too_many, start_date=date(2026, 12, 1), end_date=date(2026, 12, 1))
        )


async def test_open_meteo_normalises_and_labels_real() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=archive_payload([30.0, 32.0, 34.0]))

    results = await open_meteo(httpx.MockTransport(handler)).fetch_cell_temperatures(REQUEST)
    assert len(seen) == 1
    params = seen[0].url.params
    assert params["hourly"] == "temperature_2m"
    assert params["temperature_unit"] == "celsius"
    assert params["models"] == "era5"
    assert params["latitude"] == "6.452500"
    assert params["longitude"] == "3.392500"
    assert params["timezone"] == "UTC"
    assert params["start_date"] == "2026-12-01"
    assert params["end_date"] == "2026-12-03"
    for cell in results:
        assert cell.summary.mean_celsius == 32.0
        assert cell.summary.min_celsius == 30.0
        assert cell.summary.max_celsius == 34.0
        assert cell.provenance.data_mode is DataMode.REAL
        assert cell.provenance.contains_synthetic is False
        assert cell.provenance.attribution is not None
        assert "Open-Meteo" in cell.provenance.attribution


async def test_open_meteo_retries_transient_failures_with_backoff() -> None:
    attempts = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, json={"error": True})
        return httpx.Response(200, json=archive_payload([31.0]))

    results = await open_meteo(httpx.MockTransport(handler), sleeps=sleeps).fetch_cell_temperatures(
        REQUEST
    )
    assert attempts == 3
    assert sleeps == [0.5, 1.0]
    assert results[0].summary.mean_celsius == 31.0


async def test_open_meteo_timeout_exhausts_retries_into_provider_error() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(ProviderUnavailableError) as excinfo:
        await open_meteo(httpx.MockTransport(handler), max_retries=2).fetch_cell_temperatures(
            REQUEST
        )
    assert attempts == 3
    assert excinfo.value.http_status == 503


async def test_open_meteo_client_error_is_not_retried() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(400, json={"error": True, "reason": "bad range"})

    with pytest.raises(ProviderUnavailableError):
        await open_meteo(httpx.MockTransport(handler)).fetch_cell_temperatures(REQUEST)
    assert attempts == 1


async def test_open_meteo_incomplete_observations_are_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "hourly_units": {"temperature_2m": "\u00b0C"},
                "hourly": {"time": ["2026-12-01T00:00"], "temperature_2m": [None]},
            },
        )

    # Short series with null hours: unpublished archive data, so retryable.
    with pytest.raises(ProviderUnavailableError) as raised:
        await open_meteo(httpx.MockTransport(handler)).fetch_cell_temperatures(REQUEST)
    assert raised.value.retryable is True


def hybrid(handler: httpx.MockTransport) -> HybridWeatherProvider:
    return HybridWeatherProvider(
        real=open_meteo(handler),
        synthetic=synthetic(),
        clock=fixed_clock,
    )


async def test_hybrid_applies_synthetic_variation_with_both_sources_in_provenance() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=archive_payload([30.0, 32.0]))

    results = await hybrid(httpx.MockTransport(handler)).fetch_cell_temperatures(REQUEST)
    offsets = [synthetic().spatial_offset_celsius(cell) for cell in CELLS]
    for cell, offset in zip(results, offsets, strict=True):
        assert cell.summary.mean_celsius == round(31.0 + offset, 4)
        assert cell.provenance.data_mode is DataMode.HYBRID
        assert cell.provenance.contains_synthetic is True
        assert cell.provenance.synthetic_seed == 42
        assert "Open-Meteo" in cell.provenance.dataset
        assert "heatscope-synthetic-v1" in cell.provenance.dataset
        assert cell.provenance.attribution is not None


async def test_hybrid_fails_loudly_when_open_meteo_is_down() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": True})

    # No silent synthetic fallback: the provider error propagates.
    with pytest.raises(ProviderUnavailableError):
        await hybrid(httpx.MockTransport(handler)).fetch_cell_temperatures(REQUEST)


async def test_synthetic_golden_values_pin_the_model() -> None:
    # Golden values: changing the generation formula must fail here and
    # force a deliberate synthetic_data_version bump.
    results = await synthetic().fetch_cell_temperatures(REQUEST)
    assert results[0].summary.mean_celsius == 28.3673
    assert results[0].summary.min_celsius == 24.3714
    assert results[0].summary.max_celsius == 32.3632
    assert results[1].summary.mean_celsius == 28.3492
    offsets = [synthetic().spatial_offset_celsius(cell) for cell in CELLS]
    assert offsets == [0.3648, 0.3467]
    assert all(-3.0 <= offset <= 3.0 for offset in offsets)


async def test_synthetic_seasonal_model_is_continuous_across_equator() -> None:
    north = WeatherRequest(
        cells=(CellRef(index=0, longitude=3.39, latitude=0.1),),
        start_date=date(2026, 1, 15),
        end_date=date(2026, 1, 15),
    )
    south = WeatherRequest(
        cells=(CellRef(index=0, longitude=3.39, latitude=-0.1),),
        start_date=date(2026, 1, 15),
        end_date=date(2026, 1, 15),
    )
    north_result = await synthetic().fetch_cell_temperatures(north)
    south_result = await synthetic().fetch_cell_temperatures(south)
    difference = abs(north_result[0].summary.mean_celsius - south_result[0].summary.mean_celsius)
    assert difference < 0.5


async def test_future_dates_are_rejected_as_validation_errors() -> None:
    future = WeatherRequest(cells=CELLS, start_date=date(2027, 1, 1), end_date=date(2027, 1, 3))
    with pytest.raises(InvalidDateRangeError):
        await synthetic().fetch_cell_temperatures(future)


async def test_open_meteo_partial_or_wrong_unit_series_is_rejected() -> None:
    partial = archive_payload([30.0, 32.0, 34.0], days=1)

    def partial_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=partial)

    with pytest.raises(ProviderUnavailableError) as partial_raised:
        await open_meteo(httpx.MockTransport(partial_handler)).fetch_cell_temperatures(REQUEST)
    assert partial_raised.value.retryable is True

    fahrenheit = archive_payload([86.0])
    fahrenheit["hourly_units"] = {"temperature_2m": "\u00b0F"}

    def fahrenheit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=fahrenheit)

    with pytest.raises(ProviderUnavailableError) as fahrenheit_raised:
        await open_meteo(httpx.MockTransport(fahrenheit_handler)).fetch_cell_temperatures(REQUEST)
    # A wrong unit is malformed data, not publication lag: terminal.
    assert fahrenheit_raised.value.retryable is False


def test_factory_selects_configured_provider_and_wires_limits() -> None:
    from app.core.config import AppEnv, Settings, WeatherProviderName
    from app.integrations.weather.factory import build_weather_provider

    expected = {
        WeatherProviderName.SYNTHETIC: SyntheticWeatherProvider,
        WeatherProviderName.OPEN_METEO: OpenMeteoProvider,
        WeatherProviderName.HYBRID: HybridWeatherProvider,
    }
    for name, provider_type in expected.items():
        settings = Settings(
            _env_file=None,
            weather_provider=name,
            analysis_max_date_range_days=1,
            app_env=AppEnv.DEVELOPMENT,
            database_url="postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope",
            redis_url="redis://localhost:6379/0",
            jwt_secret_key="test-only-secret-key-with-enough-length-0123456789",
        )
        provider = build_weather_provider(settings)
        assert isinstance(provider, provider_type)


class FakeBaselineCache:
    def __init__(self) -> None:
        self.entries: dict[str, object] = {}
        self.gets = 0
        self.sets = 0

    async def get(self, key: str, expected_observation_count: int) -> object:
        self.gets += 1
        return self.entries.get(key)

    async def set(self, key: str, summary: object, retrieved_at: object) -> None:
        self.sets += 1
        self.entries[key] = (summary, retrieved_at)


async def test_open_meteo_baseline_is_cached_and_provenance_records_hit() -> None:
    from app.integrations.weather.cache import baseline_cache_key

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=archive_payload([28.0, 30.0, 32.0]))

    cache = FakeBaselineCache()
    now = [FIXED_NOW]
    provider = OpenMeteoProvider(
        base_url="https://archive-api.open-meteo.com",
        timeout_seconds=5,
        max_retries=0,
        transport=httpx.MockTransport(handler),
        clock=lambda: now[0],
        cache=cache,  # type: ignore[arg-type]
    )
    first = await provider.fetch_cell_temperatures(REQUEST)
    now[0] = FIXED_NOW + timedelta(days=2)
    second = await provider.fetch_cell_temperatures(REQUEST)
    assert calls == 1
    assert cache.sets == 1
    assert first[0].provenance.cache_hit is False
    assert second[0].provenance.cache_hit is True
    assert second[0].summary == first[0].summary
    # Provenance on a hit records the original fetch, not the cache read.
    assert first[0].provenance.retrieved_at == FIXED_NOW
    assert second[0].provenance.retrieved_at == FIXED_NOW
    assert first[0].provenance.source_resolution_meters == 25_000
    key = baseline_cache_key(
        "era5",
        6.4525,
        3.3925,
        REQUEST.start_date,
        REQUEST.end_date,
        base_url="https://archive-api.open-meteo.com",
    )
    assert key in cache.entries
    assert key.startswith("heatscope:v1:weather:era5:")


def test_baseline_cache_key_rounds_centroid() -> None:
    from app.integrations.weather.cache import baseline_cache_key

    start, end = date(2026, 12, 1), date(2026, 12, 7)
    assert baseline_cache_key("era5", 6.45251, 3.39251, start, end) == baseline_cache_key(
        "era5", 6.45254, 3.39254, start, end
    )
    assert baseline_cache_key("era5", 6.4525, 3.3925, start, end) != baseline_cache_key(
        "era5", 6.4625, 3.3925, start, end
    )


async def test_open_meteo_incomplete_data_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=archive_payload([30.0], days=1))

    with pytest.raises(ProviderUnavailableError) as raised:
        await open_meteo(httpx.MockTransport(handler)).fetch_cell_temperatures(REQUEST)
    assert raised.value.retryable is True


async def test_open_meteo_implausible_data_is_not_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=archive_payload([200.0]))

    with pytest.raises(ProviderUnavailableError) as raised:
        await open_meteo(httpx.MockTransport(handler)).fetch_cell_temperatures(REQUEST)
    assert raised.value.retryable is False


async def test_open_meteo_transient_failure_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"reason": "down"})

    with pytest.raises(ProviderUnavailableError) as raised:
        await open_meteo(httpx.MockTransport(handler), max_retries=0).fetch_cell_temperatures(
            REQUEST
        )
    assert raised.value.retryable is True
