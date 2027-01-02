import os
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.rate_limit import InMemoryRateLimiter
from app.main import create_app
from tests.conftest import require_test_database_url


@pytest.fixture
def integration_settings(settings: Settings) -> Settings:
    # An exported TEST_DATABASE_URL may point at a Compose or CI database;
    # the guard decides whether it may be used at all.
    exported = os.environ.get("HEATSCOPE_EXPORTED_TEST_DATABASE_URL")
    test_database_url = require_test_database_url(exported or settings.test_database_url or "")
    return settings.model_copy(
        update={"database_url": test_database_url, "test_database_url": test_database_url}
    )


@pytest.fixture
async def clean_database(integration_settings: Settings) -> AsyncIterator[None]:
    # Checked again at the point of truncation, not only when settings were
    # built, so no fixture override can aim the TRUNCATE elsewhere.
    database_url = require_test_database_url(integration_settings.database_url)
    engine = create_async_engine(database_url)
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "TRUNCATE alerts, monitoring_rules, api_keys, analysis_cells, analyses, "
                "refresh_sessions, areas, users "
                "RESTART IDENTITY CASCADE"
            )
        )
    await engine.dispose()
    yield


@pytest.fixture
def enqueued_analyses() -> list[object]:
    return []


@pytest.fixture
def api_app(
    integration_settings: Settings,
    clean_database: None,
    enqueued_analyses: list[object],
) -> FastAPI:
    return create_app(
        settings=integration_settings,
        readiness_checks={},
        rate_limiter=InMemoryRateLimiter(),
        analysis_enqueue=enqueued_analyses.append,
    )


@pytest.fixture
async def api_client(api_app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=api_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
