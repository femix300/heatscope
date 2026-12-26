import asyncio
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import AppEnv, Settings
from app.core.rate_limit import InMemoryRateLimiter
from app.core.security import create_access_token
from app.main import create_app

EMAIL = "peter@example.com"
PASSWORD = "correct-horse-battery"


async def register(client: AsyncClient, email: str = EMAIL) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "displayName": "Peter"},
    )
    assert response.status_code == 201, response.text
    # No Location: registration issues no token and /auth/me needs one.
    assert "location" not in response.headers
    return cast("dict[str, Any]", response.json()["data"])


async def login(client: AsyncClient, email: str = EMAIL) -> dict[str, Any]:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return cast("dict[str, Any]", response.json()["data"])


def cookie_attributes(set_cookie: str) -> list[str]:
    # Attributes only: the token value itself could contain any substring.
    return [part.strip() for part in set_cookie.split(";")[1:]]


def cookie_max_age(set_cookie: str) -> int:
    match = re.search(r"(?:^|;\s*)Max-Age=(\d+)", set_cookie)
    assert match is not None, set_cookie
    return int(match.group(1))


async def test_register_login_and_me(api_client: AsyncClient) -> None:
    user = await register(api_client)
    assert user["email"] == EMAIL
    assert "password" not in str(user).lower()

    data = await login(api_client)
    assert data["tokenType"] == "bearer"
    assert data["expiresInSeconds"] == 900
    assert data["user"]["id"] == user["id"]

    me = await api_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {data['accessToken']}"},
    )
    assert me.status_code == 200
    assert me.json()["data"]["email"] == EMAIL


async def test_register_duplicate_and_weak_password(api_client: AsyncClient) -> None:
    await register(api_client)
    duplicate = await api_client.post(
        "/api/v1/auth/register",
        json={"email": " PETER@example.com ", "password": PASSWORD},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "CONFLICT"

    weak = await api_client.post(
        "/api/v1/auth/register",
        json={"email": "other@example.com", "password": "short"},
    )
    assert weak.status_code == 400
    assert weak.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_login_failures_are_generic(api_client: AsyncClient) -> None:
    await register(api_client)
    wrong = await api_client.post(
        "/api/v1/auth/login",
        json={"email": EMAIL, "password": "wrong-password-123"},
    )
    unknown = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "wrong-password-123"},
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"] == unknown.json()["error"]
    assert wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_refresh_cookie_flags_and_rotation(api_client: AsyncClient) -> None:
    await register(api_client)
    response = await api_client.post(
        "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
    )
    assert response.headers["cache-control"] == "no-store"
    set_cookie = response.headers["set-cookie"]
    assert "heatscope_refresh=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Path=/api/v1/auth" in set_cookie
    assert "SameSite=lax" in set_cookie
    # Test settings are not production and cookie_secure is pinned off, so
    # Secure must be absent here; the production variant asserts it below.
    assert "Secure" not in cookie_attributes(set_cookie)
    # Max-Age tracks the family's absolute 7-day expiry from login.
    assert 7 * 24 * 3600 - 60 < cookie_max_age(set_cookie) <= 7 * 24 * 3600
    first_refresh = api_client.cookies["heatscope_refresh"]
    assert first_refresh not in response.text

    refreshed = await api_client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.headers["cache-control"] == "no-store"
    refreshed_cookie = refreshed.headers["set-cookie"]
    assert "Secure" not in cookie_attributes(refreshed_cookie)
    # Rotation keeps the original family expiry, so Max-Age only shrinks.
    assert 0 < cookie_max_age(refreshed_cookie) <= cookie_max_age(set_cookie)
    second_refresh = api_client.cookies["heatscope_refresh"]
    assert second_refresh != first_refresh

    api_client.cookies.clear()
    api_client.cookies.set("heatscope_refresh", first_refresh, path="/api/v1/auth")
    reuse = await api_client.post("/api/v1/auth/refresh")
    assert reuse.status_code == 401
    # Family revoked: the current token no longer works either.
    api_client.cookies.clear()
    api_client.cookies.set("heatscope_refresh", second_refresh, path="/api/v1/auth")
    after_reuse = await api_client.post("/api/v1/auth/refresh")
    assert after_reuse.status_code == 401


def fresh_client(api_app: FastAPI) -> AsyncClient:
    # Separate clients so concurrent requests share neither a cookie jar nor
    # any per-client state; the app still gives each request its own DB session.
    return AsyncClient(transport=ASGITransport(app=api_app), base_url="http://testserver")


async def post_with_refresh_cookie(api_app: FastAPI, path: str, refresh_token: str) -> Response:
    async with fresh_client(api_app) as client:
        return await client.post(path, headers={"Cookie": f"heatscope_refresh={refresh_token}"})


async def test_concurrent_refresh_with_one_cookie_succeeds_once(
    api_client: AsyncClient, api_app: FastAPI
) -> None:
    await register(api_client)
    await login(api_client)
    refresh_token = api_client.cookies["heatscope_refresh"]

    responses = await asyncio.gather(
        post_with_refresh_cookie(api_app, "/api/v1/auth/refresh", refresh_token),
        post_with_refresh_cookie(api_app, "/api/v1/auth/refresh", refresh_token),
    )

    assert sorted(response.status_code for response in responses) == [200, 401]
    winner = next(response for response in responses if response.status_code == 200)
    winner_token = winner.cookies["heatscope_refresh"]
    assert winner_token != refresh_token
    # The losing presentation is reuse, so the family, winner included, is revoked.
    after = await post_with_refresh_cookie(api_app, "/api/v1/auth/refresh", winner_token)
    assert after.status_code == 401


async def test_refresh_racing_logout_leaves_no_live_session(
    api_client: AsyncClient, api_app: FastAPI
) -> None:
    await register(api_client)
    await login(api_client)
    refresh_token = api_client.cookies["heatscope_refresh"]

    refreshed, logout = await asyncio.gather(
        post_with_refresh_cookie(api_app, "/api/v1/auth/refresh", refresh_token),
        post_with_refresh_cookie(api_app, "/api/v1/auth/logout", refresh_token),
    )

    assert logout.status_code == 200
    # Either logout wins and refresh is rejected, or refresh wins and logout
    # then revokes the newly issued token with the rest of the family.
    assert refreshed.status_code in (200, 401)
    tokens = [refresh_token]
    issued = refreshed.cookies.get("heatscope_refresh")
    if issued:
        tokens.append(issued)
    for token in tokens:
        after = await post_with_refresh_cookie(api_app, "/api/v1/auth/refresh", token)
        assert after.status_code == 401


async def test_logout_invalidates_refresh(api_client: AsyncClient) -> None:
    await register(api_client)
    await login(api_client)
    pre_logout_token = api_client.cookies["heatscope_refresh"]
    logout = await api_client.post("/api/v1/auth/logout")
    assert logout.status_code == 200
    assert logout.json()["data"]["message"] == "Logged out successfully."
    clearing_cookie = logout.headers["set-cookie"]
    assert clearing_cookie.split(";", 1)[0] in (
        "heatscope_refresh=",
        'heatscope_refresh=""',
    )
    assert "Max-Age=0" in clearing_cookie
    assert "Path=/api/v1/auth" in clearing_cookie
    # Re-presenting the captured token proves server-side revocation, not just
    # that the browser was told to drop the cookie.
    api_client.cookies.clear()
    api_client.cookies.set("heatscope_refresh", pre_logout_token, path="/api/v1/auth")
    refreshed = await api_client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 401


async def test_me_requires_valid_token(api_client: AsyncClient) -> None:
    missing = await api_client.get("/api/v1/auth/me")
    assert missing.status_code == 401
    invalid = await api_client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-token"}
    )
    assert invalid.status_code == 401
    assert invalid.json()["error"]["code"] == "UNAUTHORIZED"


async def test_auth_rate_limit_returns_429(api_client: AsyncClient) -> None:
    await register(api_client)
    statuses = []
    for attempt in range(12):
        response = await api_client.post(
            "/api/v1/auth/login",
            json={"email": EMAIL, "password": "wrong-password-123"},
        )
        if attempt == 0:
            # Allowed responses carry the most specific bucket: the
            # per-account limit of 5, not the per-IP limit of 10.
            assert response.headers["x-ratelimit-limit"] == "5"
            assert response.headers["x-ratelimit-remaining"] == "4"
        statuses.append(response.status_code)
    assert 429 in statuses
    limited = await api_client.post(
        "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert limited.headers["retry-after"]
    assert limited.headers["x-ratelimit-limit"] in ("5", "10")
    assert limited.headers["x-ratelimit-remaining"] == "0"


async def test_register_rate_limit_does_not_lock_out_login(api_client: AsyncClient) -> None:
    # Register is 10 per hour per IP in its own bucket, separate from login.
    first = await api_client.post(
        "/api/v1/auth/register",
        json={"email": "user0@example.com", "password": PASSWORD, "displayName": "Peter"},
    )
    assert first.status_code == 201, first.text
    assert first.headers["x-ratelimit-limit"] == "10"
    assert first.headers["x-ratelimit-remaining"] == "9"
    for index in range(1, 10):
        await register(api_client, email=f"user{index}@example.com")
    limited = await api_client.post(
        "/api/v1/auth/register",
        json={"email": "one-more@example.com", "password": PASSWORD},
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert limited.headers["x-ratelimit-limit"] == "10"
    assert limited.headers["x-ratelimit-remaining"] == "0"
    assert limited.headers["retry-after"]

    data = await login(api_client, email="user0@example.com")
    assert data["tokenType"] == "bearer"


async def test_refresh_rate_limit_caps_token_replay(
    api_client: AsyncClient, api_app: FastAPI
) -> None:
    await register(api_client)
    await login(api_client)
    refresh_token = api_client.cookies["heatscope_refresh"]
    statuses = []
    for _ in range(31):
        response = await post_with_refresh_cookie(api_app, "/api/v1/auth/refresh", refresh_token)
        statuses.append(response.status_code)
    # First presentation rotates, replays are reuse (401) until the refresh
    # bucket for that token (30 per hour) is exhausted.
    assert statuses[0] == 200
    assert statuses[1] == 401
    assert statuses[-1] == 429


async def test_cross_origin_login_is_rejected(api_client: AsyncClient) -> None:
    await register(api_client)
    forged = await api_client.post(
        "/api/v1/auth/login",
        json={"email": EMAIL, "password": PASSWORD},
        headers={"Origin": "https://evil.example.com"},
    )
    assert forged.status_code == 403
    assert forged.json()["error"]["code"] == "FORBIDDEN"

    allowed = await api_client.post(
        "/api/v1/auth/login",
        json={"email": EMAIL, "password": PASSWORD},
        headers={"Origin": "http://localhost:4200"},
    )
    assert allowed.status_code == 200, allowed.text


async def test_production_refresh_cookie_is_secure(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    await register(api_client)
    production_settings = integration_settings.model_copy(
        update={"app_env": AppEnv.PRODUCTION, "cookie_secure": True}
    )
    production_app = create_app(
        settings=production_settings,
        readiness_checks={},
        rate_limiter=InMemoryRateLimiter(),
    )
    async with fresh_client(production_app) as client:
        response = await client.post(
            "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
        )
        assert response.status_code == 200, response.text
        set_cookie = response.headers["set-cookie"]
        assert "Secure" in cookie_attributes(set_cookie)
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie
        assert 7 * 24 * 3600 - 60 < cookie_max_age(set_cookie) <= 7 * 24 * 3600
        assert response.headers["strict-transport-security"].startswith("max-age=")

        # httpx will not send a Secure cookie over the http test transport,
        # so present it explicitly like the concurrency tests do.
        refresh_token = set_cookie.split(";", 1)[0].split("=", 1)[1]
        refreshed = await client.post(
            "/api/v1/auth/refresh",
            headers={"Cookie": f"heatscope_refresh={refresh_token}"},
        )
        assert refreshed.status_code == 200, refreshed.text
        refreshed_cookie = refreshed.headers["set-cookie"]
        assert "Secure" in cookie_attributes(refreshed_cookie)
        assert 0 < cookie_max_age(refreshed_cookie) <= cookie_max_age(set_cookie)


async def test_expired_access_token_is_rejected_over_http(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    user = await register(api_client)
    expired = create_access_token(
        integration_settings,
        uuid.UUID(user["id"]),
        "user",
        now=datetime.now(UTC) - timedelta(minutes=16),
    )
    response = await api_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    assert response.headers["www-authenticate"] == "Bearer"


async def test_inactive_user_cannot_log_in_or_use_existing_tokens(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    user = await register(api_client)
    data = await login(api_client)
    headers = {"Authorization": f"Bearer {data['accessToken']}"}
    assert (await api_client.get("/api/v1/auth/me", headers=headers)).status_code == 200

    engine = create_async_engine(integration_settings.database_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE users SET is_active = false WHERE id = CAST(:id AS uuid)"),
                {"id": user["id"]},
            )
    finally:
        await engine.dispose()

    me = await api_client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 401
    assert me.json()["error"]["code"] == "UNAUTHORIZED"

    # The refresh cookie from before deactivation no longer rotates.
    refreshed = await api_client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 401

    # Login stays generic: deactivation is not distinguishable from a wrong
    # password.
    relogin = await api_client.post(
        "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
    )
    assert relogin.status_code == 401
    assert relogin.json()["error"]["code"] == "INVALID_CREDENTIALS"
