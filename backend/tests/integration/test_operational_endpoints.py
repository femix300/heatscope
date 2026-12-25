from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


async def check_ok() -> bool:
    return True


async def check_failing() -> bool:
    return False


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    app = create_app(
        settings=settings,
        readiness_checks={"database": check_ok, "redis": check_ok},
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        yield test_client


async def test_healthz_returns_ok_without_envelope(client: AsyncClient) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_readyz_reports_each_dependency_check(client: AsyncClient) -> None:
    response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "checks": {"database": "ok", "redis": "ok"}}


async def test_readyz_returns_503_when_a_dependency_fails(settings: Settings) -> None:
    app = create_app(
        settings=settings,
        readiness_checks={"database": check_ok, "redis": check_failing},
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        response = await test_client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"ok": False, "checks": {"database": "ok", "redis": "error"}}


async def test_unknown_route_returns_not_found_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"
    assert body["meta"]["requestId"] == response.headers["x-request-id"]


async def test_request_id_header_is_propagated(client: AsyncClient) -> None:
    response = await client.get("/healthz", headers={"X-Request-Id": "request-from-client"})
    assert response.headers["x-request-id"] == "request-from-client"


async def test_oversized_body_is_rejected_with_payload_too_large(
    settings: Settings,
) -> None:
    small_limit_settings = settings.model_copy(update={"request_body_limit_bytes": 1024})
    app = create_app(settings=small_limit_settings, readiness_checks={})
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        response = await test_client.post(
            "/api/v1/anything",
            content=b"x" * 2048,
            headers={"Content-Type": "application/json"},
        )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_validation_failure_returns_field_details(settings: Settings) -> None:
    from pydantic import BaseModel, Field

    class ProbeRequest(BaseModel):
        name: str = Field(min_length=3)

    app = create_app(settings=settings, readiness_checks={})

    @app.post("/api/v1/probe")
    async def probe(payload: ProbeRequest) -> dict[str, str]:
        return {"name": payload.name}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        response = await test_client.post("/api/v1/probe", json={"name": "ab"})
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"][0]["field"] == "name"


async def test_chunked_oversized_body_is_rejected(settings: Settings) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b"x" * 700
        yield b"y" * 700

    small_limit_settings = settings.model_copy(update={"request_body_limit_bytes": 1024})
    app = create_app(settings=small_limit_settings, readiness_checks={})
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        # An async generator body is sent chunked, with no Content-Length
        # for the size limit to trust.
        response = await test_client.post(
            "/api/v1/anything",
            content=chunks(),
            headers={"Content-Type": "application/json"},
        )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"
