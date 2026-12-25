import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import redis.asyncio as redis_asyncio

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger("app.rate_limit")


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class RateLimiter(Protocol):
    async def check(
        self, bucket: str, identity: str, limit: int, window_seconds: int
    ) -> RateLimitDecision: ...


class InMemoryRateLimiter:
    """Fixed-window limiter in this process.

    Used as the fallback when Redis is unreachable, so auth buckets keep
    limiting per worker instead of failing open to unlimited credential
    stuffing or failing closed and locking every login out. The effective
    limit during an outage is the configured limit times the worker count.
    """

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._counts: dict[tuple[str, str, int, int], int] = {}

    async def check(
        self, bucket: str, identity: str, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        now = self._clock()
        window = int(now) // window_seconds
        if len(self._counts) > 4096:
            self._counts = {
                key: count for key, count in self._counts.items() if (key[3] + 1) * key[2] > now
            }
        key = (bucket, identity, window_seconds, window)
        count = self._counts.get(key, 0) + 1
        self._counts[key] = count
        retry_after = max(math.ceil((window + 1) * window_seconds - now), 1)
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(limit - count, 0),
            retry_after_seconds=retry_after if count > limit else 0,
        )


class RedisRateLimiter:
    """Fixed-window limiter backed by Redis, with an in-process fallback."""

    def __init__(
        self,
        settings: Settings,
        client: redis_asyncio.Redis | None = None,
        fallback: InMemoryRateLimiter | None = None,
    ) -> None:
        timeout = settings.rate_limit_redis_timeout_seconds
        self._client = client or redis_asyncio.from_url(
            settings.redis_url,
            socket_connect_timeout=timeout,
            socket_timeout=timeout,
        )
        self._fallback = fallback or InMemoryRateLimiter()

    async def check(
        self, bucket: str, identity: str, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        window = int(time.time()) // window_seconds
        key = f"heatscope:v1:ratelimit:{bucket}:{identity}:{window}"
        try:
            async with self._client.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.ttl(key)
                count, ttl = await pipe.execute()
                if ttl < 0:
                    await self._client.expire(key, window_seconds)
                    ttl = window_seconds
        except Exception:
            logger.warning(
                "rate_limit_backend_unavailable",
                extra={"event": "rate_limit_backend_unavailable", "bucket": bucket},
            )
            return await self._fallback.check(bucket, identity, limit, window_seconds)
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(limit - count, 0),
            retry_after_seconds=max(int(ttl), 1) if count > limit else 0,
        )
