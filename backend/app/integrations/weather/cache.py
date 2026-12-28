import json
import logging
from datetime import date
from typing import Protocol

import redis.asyncio as redis_asyncio

from app.core.config import Settings
from app.integrations.weather.provider import TemperatureSummary

logger = logging.getLogger("app.integrations.weather.cache")


def baseline_cache_key(
    model: str, latitude: float, longitude: float, start_date: date, end_date: date
) -> str:
    # Centroid rounded to 4 decimals (about 11 m): identical analyses hit,
    # neighbouring areas do not silently share a baseline sampled elsewhere.
    return (
        f"heatscope:v1:weather:{model}:{latitude:.4f}:{longitude:.4f}:"
        f"{start_date.isoformat()}:{end_date.isoformat()}"
    )


class WeatherBaselineCache(Protocol):
    """Cache for the real baseline series summary only.

    Synthetic offsets are deterministic and recomputed, never cached as if
    they were measurements.
    """

    async def get(self, key: str) -> TemperatureSummary | None: ...

    async def set(self, key: str, summary: TemperatureSummary) -> None: ...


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

    async def get(self, key: str) -> TemperatureSummary | None:
        try:
            raw = await self._client.get(key)
        except Exception:
            logger.warning("weather_cache_unavailable operation=get")
            return None
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
            return TemperatureSummary(
                mean_celsius=float(payload["mean_celsius"]),
                min_celsius=float(payload["min_celsius"]),
                max_celsius=float(payload["max_celsius"]),
                observation_count=int(payload["observation_count"]),
            )
        except (ValueError, KeyError, TypeError):
            # A corrupt entry is a miss, not a failed analysis.
            logger.warning("weather_cache_corrupt_entry")
            return None

    async def set(self, key: str, summary: TemperatureSummary) -> None:
        payload = json.dumps(
            {
                "mean_celsius": summary.mean_celsius,
                "min_celsius": summary.min_celsius,
                "max_celsius": summary.max_celsius,
                "observation_count": summary.observation_count,
            }
        )
        try:
            await self._client.set(key, payload, ex=self._ttl_seconds)
        except Exception:
            logger.warning("weather_cache_unavailable operation=set")

    async def close(self) -> None:
        await self._client.aclose()
