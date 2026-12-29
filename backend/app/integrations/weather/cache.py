import hashlib
import json
import logging
import math
from datetime import UTC, date, datetime
from typing import Any, Protocol

import redis.asyncio as redis_asyncio

from app.core.config import Settings
from app.integrations.weather.provider import TemperatureSummary

logger = logging.getLogger("app.integrations.weather.cache")

_PAYLOAD_FIELDS = frozenset(
    {"mean_celsius", "min_celsius", "max_celsius", "observation_count", "retrieved_at"}
)


def _format_coordinate(value: float) -> str:
    formatted = f"{value:.4f}"
    # -0.0 and tiny negatives rounding to zero must key identically to 0.0,
    # or the same centroid misses its own cache entry across the equator
    # or prime meridian.
    return "0.0000" if formatted == "-0.0000" else formatted


def baseline_cache_key(
    model: str,
    latitude: float,
    longitude: float,
    start_date: date,
    end_date: date,
    *,
    base_url: str = "",
) -> str:
    # Centroid rounded to 4 decimals (about 11 m): identical analyses hit,
    # neighbouring areas do not silently share a baseline sampled elsewhere.
    # The base URL hash keeps a repointed provider (mirror, test double,
    # future API version) from reading another source's cached baseline.
    source = hashlib.sha256(base_url.encode()).hexdigest()[:16]
    return (
        f"heatscope:v1:weather:{model}:{source}:"
        f"{_format_coordinate(latitude)}:{_format_coordinate(longitude)}:"
        f"{start_date.isoformat()}:{end_date.isoformat()}"
    )


class WeatherBaselineCache(Protocol):
    """Cache for the real baseline series summary only.

    Synthetic offsets are deterministic and recomputed, never cached as if
    they were measurements. The retrieval time travels with the summary so
    provenance on a hit records when the data was actually fetched, not
    when the cache happened to be read.
    """

    async def get(
        self, key: str, expected_observation_count: int
    ) -> tuple[TemperatureSummary, datetime] | None: ...

    async def set(self, key: str, summary: TemperatureSummary, retrieved_at: datetime) -> None: ...


def _valid_temperature(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    if not math.isfinite(number) or not -100.0 <= number <= 70.0:
        return None
    return number


def _parse_payload(
    raw: Any, expected_observation_count: int
) -> tuple[TemperatureSummary, datetime] | None:
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict) or set(payload) != _PAYLOAD_FIELDS:
        return None
    mean = _valid_temperature(payload["mean_celsius"])
    minimum = _valid_temperature(payload["min_celsius"])
    maximum = _valid_temperature(payload["max_celsius"])
    count = payload["observation_count"]
    if mean is None or minimum is None or maximum is None:
        return None
    if not minimum <= mean <= maximum:
        return None
    if isinstance(count, bool) or not isinstance(count, int):
        return None
    # A summary over fewer hours than the range claims is not the baseline
    # for this key, whatever wrote it.
    if count != expected_observation_count:
        return None
    retrieved_raw = payload["retrieved_at"]
    if not isinstance(retrieved_raw, str):
        return None
    try:
        retrieved_at = datetime.fromisoformat(retrieved_raw)
    except ValueError:
        return None
    if retrieved_at.tzinfo is None:
        return None
    summary = TemperatureSummary(
        mean_celsius=mean,
        min_celsius=minimum,
        max_celsius=maximum,
        observation_count=count,
    )
    return summary, retrieved_at.astimezone(UTC)


class RedisWeatherBaselineCache:
    """Cache-aside store that fails open: Redis down means a live fetch."""

    def __init__(
        self,
        settings: Settings,
        client: redis_asyncio.Redis | None = None,
    ) -> None:
        timeout = settings.rate_limit_redis_timeout_seconds
        self._client = client or redis_asyncio.from_url(
            settings.redis_url,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
        )
        self._ttl_seconds = settings.weather_cache_ttl_seconds

    async def get(
        self, key: str, expected_observation_count: int
    ) -> tuple[TemperatureSummary, datetime] | None:
        try:
            raw = await self._client.get(key)
        except Exception:
            logger.warning("weather_cache_unavailable operation=get")
            return None
        if raw is None:
            return None
        parsed = _parse_payload(raw, expected_observation_count)
        if parsed is None:
            # A corrupt entry is a miss, not a failed analysis, and it is
            # deleted so the live fetch that follows can replace it instead
            # of every later analysis tripping over the same entry.
            logger.warning("weather_cache_corrupt_entry")
            try:
                await self._client.delete(key)
            except Exception:
                logger.warning("weather_cache_unavailable operation=delete")
            return None
        return parsed

    async def set(self, key: str, summary: TemperatureSummary, retrieved_at: datetime) -> None:
        payload = json.dumps(
            {
                "mean_celsius": summary.mean_celsius,
                "min_celsius": summary.min_celsius,
                "max_celsius": summary.max_celsius,
                "observation_count": summary.observation_count,
                "retrieved_at": retrieved_at.astimezone(UTC).isoformat(),
            }
        )
        try:
            await self._client.set(key, payload, ex=self._ttl_seconds)
        except Exception:
            logger.warning("weather_cache_unavailable operation=set")

    async def close(self) -> None:
        await self._client.aclose()
