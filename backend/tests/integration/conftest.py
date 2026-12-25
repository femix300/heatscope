from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.rate_limit import RateLimitDecision
from app.main import create_app


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self.counts: dict[tuple[str, str], int] = {}

    async def check(
        self, bucket: str, identity: str, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        key = (bucket, identity)
        self.counts[key] = self.counts.get(key, 0) + 1
        count = self.counts[key]
        return RateLimitDecision(
            allowed=count <= limit,
            limit=limit,
            remaining=max(limit - count, 0),
            retry_after_seconds=window_seconds if count > limit else 0,
        )


@pytest.fixture
def integration_settings(settings: Settings) -> Settings:
    assert settings.test_database_url is not None
    assert "test" in settings.test_database_url
    return settings.model_copy(update={"database_url": settings.test_database_url})


@pytest.fixture
async def clean_database(integration_settings: Settings) -> AsyncIterator[None]:
    engine = create_async_engine(integration_settings.database_url)
    async with engine.begin() as connection:
        await connection.execute(
            text("TRUNCATE refresh_sessions, areas, users RESTART IDENTITY CASCADE")
        )
    await engine.dispose()
    yield


@pytest.fixture
def api_app(integration_settings: Settings, clean_database: None) -> FastAPI:
    return create_app(
        settings=integration_settings,
        readiness_checks={},
        rate_limiter=InMemoryRateLimiter(),
    )


@pytest.fixture
async def api_client(api_app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=api_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
