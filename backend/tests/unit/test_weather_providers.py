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

    with pytest.raises(ProviderUnavailableError):
        await open_meteo(httpx.MockTransport(handler)).fetch_cell_temperatures(REQUEST)


def hybrid(handler: httpx.MockTransport) -> HybridWeatherProvider:
    return HybridWeatherProvider(
        real=open_meteo(handler),
        synthetic=synthetic(),
        synthetic_seed=42,
        synthetic_version=1,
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
