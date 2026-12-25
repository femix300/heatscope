import time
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


class RedisRateLimiter:
    """Fixed-window limiter. Fails open: Redis being down must not take the API down."""

    def __init__(self, settings: Settings) -> None:
        self._client = redis_asyncio.from_url(settings.redis_url, socket_connect_timeout=1)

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
            return RateLimitDecision(True, limit, limit, 0)
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(limit - count, 0),
            retry_after_seconds=max(int(ttl), 1) if count > limit else 0,
        )
