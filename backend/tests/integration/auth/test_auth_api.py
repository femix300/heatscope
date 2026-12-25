from typing import Any, cast

from httpx import AsyncClient

EMAIL = "peter@example.com"
PASSWORD = "correct-horse-battery"


async def register(client: AsyncClient, email: str = EMAIL) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "displayName": "Peter"},
    )
    assert response.status_code == 201, response.text
    return cast("dict[str, Any]", response.json()["data"])


async def login(client: AsyncClient, email: str = EMAIL) -> dict[str, Any]:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return cast("dict[str, Any]", response.json()["data"])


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
    set_cookie = response.headers["set-cookie"]
    assert "heatscope_refresh=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Path=/api/v1/auth" in set_cookie
    assert "SameSite=lax" in set_cookie
    first_refresh = api_client.cookies["heatscope_refresh"]
    assert first_refresh not in response.text

    refreshed = await api_client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200, refreshed.text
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


async def test_logout_invalidates_refresh(api_client: AsyncClient) -> None:
    await register(api_client)
    await login(api_client)
    logout = await api_client.post("/api/v1/auth/logout")
    assert logout.status_code == 204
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
    for _ in range(12):
        response = await api_client.post(
            "/api/v1/auth/login",
            json={"email": EMAIL, "password": "wrong-password-123"},
        )
        statuses.append(response.status_code)
    assert 429 in statuses
    limited = await api_client.post(
        "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert limited.headers["retry-after"]
