import json
from datetime import UTC, date, datetime
from typing import Any, cast

import pytest
import redis.asyncio as redis_asyncio

from app.core.config import Settings
from app.integrations.weather.cache import RedisWeatherBaselineCache, baseline_cache_key
from app.integrations.weather.provider import TemperatureSummary

RETRIEVED_AT = datetime(2026, 12, 20, 8, 30, tzinfo=UTC)
SUMMARY = TemperatureSummary(
    mean_celsius=30.0, min_celsius=25.0, max_celsius=35.0, observation_count=72
)
KEY = "heatscope:v1:weather:test"


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.deleted: list[str] = []
        self.fail = False

    async def get(self, key: str) -> Any:
        if self.fail:
            raise ConnectionError("redis down")
        return self.store.get(key)

    async def set(self, key: str, value: Any, ex: int | None = None) -> None:
        if self.fail:
            raise ConnectionError("redis down")
        self.store[key] = value

    async def delete(self, key: str) -> None:
        if self.fail:
            raise ConnectionError("redis down")
        self.deleted.append(key)
        self.store.pop(key, None)

    async def aclose(self) -> None:
        return None


def make_cache(settings: Settings, client: FakeRedis) -> RedisWeatherBaselineCache:
    return RedisWeatherBaselineCache(settings, client=cast("redis_asyncio.Redis", client))


def payload(**overrides: Any) -> str:
    body: dict[str, Any] = {
        "mean_celsius": 30.0,
        "min_celsius": 25.0,
        "max_celsius": 35.0,
        "observation_count": 72,
        "retrieved_at": RETRIEVED_AT.isoformat(),
    }
    body.update(overrides)
    return json.dumps(body)


async def test_cache_round_trip_returns_summary_and_retrieved_at(settings: Settings) -> None:
    client = FakeRedis()
    cache = make_cache(settings, client)
    await cache.set(KEY, SUMMARY, RETRIEVED_AT)
    stored = json.loads(client.store[KEY])
    assert stored["retrieved_at"] == RETRIEVED_AT.isoformat()
    hit = await cache.get(KEY, 72)
    assert hit == (SUMMARY, RETRIEVED_AT)
    assert client.deleted == []


async def test_cache_miss_is_none(settings: Settings) -> None:
    cache = make_cache(settings, FakeRedis())
    assert await cache.get(KEY, 72) is None


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps([30.0, 25.0, 35.0]),
        payload(mean_celsius=True),
        payload(mean_celsius="30.0"),
        payload(mean_celsius=float("nan")),
        payload(max_celsius=float("inf")),
        payload(mean_celsius=100.0),
        payload(min_celsius=-101.0),
        payload(min_celsius=31.0),
        payload(max_celsius=29.0),
        payload(observation_count=True),
        payload(observation_count="72"),
        payload(observation_count=71),
        payload(retrieved_at="not-a-date"),
        payload(retrieved_at="2026-12-20T08:30:00"),
        payload(retrieved_at=12345),
        payload(unexpected="field"),
        json.dumps({"mean_celsius": 30.0}),
    ],
)
async def test_corrupt_cache_entry_is_a_miss_and_is_deleted(settings: Settings, raw: str) -> None:
    client = FakeRedis()
    client.store[KEY] = raw
    cache = make_cache(settings, client)
    assert await cache.get(KEY, 72) is None
    assert client.deleted == [KEY]
    assert KEY not in client.store


async def test_cache_fails_open_when_redis_is_down(settings: Settings) -> None:
    client = FakeRedis()
    client.fail = True
    cache = make_cache(settings, client)
    assert await cache.get(KEY, 72) is None
    # Set and the corrupt-entry delete swallow Redis failures too.
    await cache.set(KEY, SUMMARY, RETRIEVED_AT)
    client.store[KEY] = "not json"
    assert await cache.get(KEY, 72) is None


def test_cache_key_includes_base_url_and_normalises_negative_zero() -> None:
    start, end = date(2026, 12, 1), date(2026, 12, 7)
    base = baseline_cache_key(
        "era5", 6.45, 3.39, start, end, base_url="https://archive-api.open-meteo.com"
    )
    other_source = baseline_cache_key(
        "era5", 6.45, 3.39, start, end, base_url="https://mirror.example.com"
    )
    assert base != other_source
    assert baseline_cache_key("era5", -0.0, -0.0, start, end) == baseline_cache_key(
        "era5", 0.0, 0.0, start, end
    )
    assert baseline_cache_key("era5", -0.00001, 3.39, start, end) == baseline_cache_key(
        "era5", 0.0, 3.39, start, end
    )
