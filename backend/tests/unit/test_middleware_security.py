import hashlib
import logging
import uuid
from collections.abc import AsyncIterator
from typing import cast

import pytest
import redis.asyncio as redis_asyncio
from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.middleware import (
    BodySizeLimitMiddleware,
    CsrfOriginMiddleware,
    RateLimitMiddleware,
    client_ip_identity,
)
from app.core.rate_limit import InMemoryRateLimiter, RedisRateLimiter
from app.core.security import create_access_token
from app.main import create_app as create_real_app

LOGIN = "/api/v1/auth/login"
REGISTER = "/api/v1/auth/register"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"


async def _echo(request: Request) -> JSONResponse:
    body = await request.body()
    return JSONResponse(
        {
            "path": request.url.path,
            "body": body.decode(),
            "contentLength": request.headers.get("content-length"),
        }
    )


def make_app(settings: Settings, limit_bytes: int = 1024) -> Starlette:
    app = Starlette(
        routes=[Route("/{path:path}", _echo, methods=["GET", "POST", "PATCH", "DELETE", "PUT"])]
    )
    # Same relative order as the real app: body size, then CSRF, then limits.
    app.add_middleware(RateLimitMiddleware, settings=settings, rate_limiter=InMemoryRateLimiter())
    app.add_middleware(CsrfOriginMiddleware, settings=settings)
    app.add_middleware(BodySizeLimitMiddleware, limit_bytes=limit_bytes)
    return app


def client_for(app: Starlette, ip: str = "127.0.0.1") -> AsyncClient:
    transport = ASGITransport(app=app, client=(ip, 12345))
    return AsyncClient(transport=transport, base_url="http://testserver")


def with_limits(settings: Settings, **overrides: object) -> Settings:
    return settings.model_copy(update=overrides)


async def test_register_and_login_buckets_are_separate(settings: Settings) -> None:
    limited = with_limits(
        settings,
        rate_limit_register_per_hour=2,
        rate_limit_login_ip_per_minute=2,
        rate_limit_login_account_per_15_minutes=100,
    )
    async with client_for(make_app(limited)) as client:
        for index in range(2):
            response = await client.post(REGISTER, json={"email": f"user{index}@example.com"})
            assert response.status_code == 200
        assert (await client.post(REGISTER, json={"email": "x@example.com"})).status_code == 429
        # Register spam must not lock out logins from the same IP.
        for index in range(2):
            response = await client.post(
                LOGIN, json={"email": f"user{index}@example.com", "password": "x"}
            )
            assert response.status_code == 200

    async with client_for(make_app(limited)) as client:
        for index in range(2):
            response = await client.post(
                LOGIN, json={"email": f"user{index}@example.com", "password": "x"}
            )
            assert response.status_code == 200
        response = await client.post(LOGIN, json={"email": "y@example.com", "password": "x"})
        assert response.status_code == 429
        # And login spam must not lock out registration.
        assert (await client.post(REGISTER, json={"email": "z@example.com"})).status_code == 200


async def test_login_account_limit_applies_across_ips(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    limited = with_limits(
        settings,
        rate_limit_login_ip_per_minute=100,
        rate_limit_login_account_per_15_minutes=3,
    )
    app = make_app(limited)
    payload = {"email": " Ada@Example.com ", "password": "wrong"}
    with caplog.at_level(logging.WARNING, logger="app.http"):
        async with client_for(app, "1.1.1.1") as first, client_for(app, "2.2.2.2") as second:
            for client in (first, first, second):
                response = await client.post(LOGIN, json=payload)
                assert response.status_code == 200
                # The buffered body reaches the handler intact.
                assert "Ada@Example.com" in response.json()["body"]
            limited_response = await second.post(LOGIN, json=payload)
            assert limited_response.status_code == 429
            assert limited_response.json()["error"]["code"] == "RATE_LIMITED"
            assert limited_response.headers["x-ratelimit-limit"] == "3"
            assert limited_response.headers["x-ratelimit-remaining"] == "0"
            assert int(limited_response.headers["retry-after"]) > 0
            # A different account from the same IP is unaffected.
            other = await second.post(
                LOGIN, json={"email": "grace@example.com", "password": "wrong"}
            )
            assert other.status_code == 200
    records = [r for r in caplog.records if vars(r).get("event") == "rate_limit_exceeded"]
    assert len(records) == 1
    assert vars(records[0])["bucket"] == "login_account"
    assert vars(records[0])["endpoint"] == LOGIN
    expected_identity = hashlib.sha256(b"ada@example.com").hexdigest()
    assert vars(records[0])["identity"] == expected_identity
    assert "ada@example.com" not in caplog.text


async def test_register_hourly_limit_and_headers(settings: Settings) -> None:
    limited = with_limits(settings, rate_limit_register_per_hour=2)
    async with client_for(make_app(limited)) as client:
        first = await client.post(REGISTER, json={"email": "a@example.com"})
        assert first.headers["x-ratelimit-limit"] == "2"
        assert first.headers["x-ratelimit-remaining"] == "1"
        second = await client.post(REGISTER, json={"email": "b@example.com"})
        assert second.headers["x-ratelimit-remaining"] == "0"
        third = await client.post(REGISTER, json={"email": "c@example.com"})
        assert third.status_code == 429
        assert 0 < int(third.headers["retry-after"]) <= 3600


async def test_refresh_limit_is_per_presented_token(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    limited = with_limits(
        settings, rate_limit_refresh_per_hour=2, rate_limit_unauthenticated_per_minute=100
    )
    with caplog.at_level(logging.WARNING, logger="app.http"):
        async with client_for(make_app(limited)) as client:
            cookie = {"Cookie": "heatscope_refresh=token-a-value"}
            assert (await client.post(REFRESH, headers=cookie)).status_code == 200
            assert (await client.post(REFRESH, headers=cookie)).status_code == 200
            third = await client.post(REFRESH, headers=cookie)
            assert third.status_code == 429
            assert third.headers["x-ratelimit-limit"] == "2"
            other = await client.post(
                REFRESH, headers={"Cookie": "heatscope_refresh=token-b-value"}
            )
            assert other.status_code == 200
            assert (await client.post(REFRESH)).status_code == 200
    assert "token-a-value" not in caplog.text


async def test_general_unauthenticated_bucket(settings: Settings) -> None:
    limited = with_limits(settings, rate_limit_unauthenticated_per_minute=2)
    async with client_for(make_app(limited)) as client:
        assert (await client.get("/api/v1/areas")).status_code == 200
        assert (await client.get("/api/v1/areas")).status_code == 200
        assert (await client.get("/api/v1/areas")).status_code == 429
        # Operational endpoints outside the API prefix are not limited.
        for _ in range(3):
            health = await client.get("/healthz")
            assert health.status_code == 200
            assert "x-ratelimit-limit" not in health.headers


async def test_general_authenticated_bucket_is_per_user(settings: Settings) -> None:
    limited = with_limits(
        settings, rate_limit_default_per_minute=2, rate_limit_unauthenticated_per_minute=1
    )
    token = create_access_token(limited, uuid.uuid4(), "user")
    other_token = create_access_token(limited, uuid.uuid4(), "user")
    async with client_for(make_app(limited)) as client:
        headers = {"Authorization": f"Bearer {token}"}
        first = await client.get("/api/v1/areas", headers=headers)
        assert first.headers["x-ratelimit-limit"] == "2"
        assert (await client.get("/api/v1/areas", headers=headers)).status_code == 200
        assert (await client.get("/api/v1/areas", headers=headers)).status_code == 429
        other = await client.get(
            "/api/v1/areas", headers={"Authorization": f"Bearer {other_token}"}
        )
        assert other.status_code == 200

    # An invalid token does not earn the authenticated bucket.
    async with client_for(make_app(limited)) as client:
        headers = {"Authorization": "Bearer not-a-token"}
        assert (await client.get("/api/v1/areas", headers=headers)).status_code == 200
        assert (await client.get("/api/v1/areas", headers=headers)).status_code == 429


async def test_rate_limiting_can_be_disabled_but_csrf_still_applies(
    settings: Settings,
) -> None:
    disabled = with_limits(settings, rate_limit_enabled=False, rate_limit_register_per_hour=1)
    async with client_for(make_app(disabled)) as client:
        for _ in range(3):
            response = await client.post(REGISTER, json={"email": "a@example.com"})
            assert response.status_code == 200
            assert "x-ratelimit-limit" not in response.headers
        forged = await client.post(
            REGISTER,
            json={"email": "a@example.com"},
            headers={"Origin": "https://evil.example.com"},
        )
        assert forged.status_code == 403


@pytest.mark.parametrize("path", [LOGIN, REGISTER, REFRESH, LOGOUT])
async def test_csrf_rejects_unlisted_origin(settings: Settings, path: str) -> None:
    async with client_for(make_app(settings)) as client:
        response = await client.post(path, headers={"Origin": "https://evil.example.com"})
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "FORBIDDEN"


async def test_csrf_allows_listed_absent_and_referer_origins(settings: Settings) -> None:
    configured = with_limits(settings, cors_allowed_origins=["https://app.example.com"])
    async with client_for(make_app(configured)) as client:
        allowed = await client.post(REFRESH, headers={"Origin": "https://app.example.com"})
        assert allowed.status_code == 200
        # Default ports and host case do not make a different origin.
        default_port = await client.post(REFRESH, headers={"Origin": "https://APP.example.com:443"})
        assert default_port.status_code == 200
        # No Origin or Referer: a non-browser client, which CSRF cannot trick.
        assert (await client.post(REFRESH)).status_code == 200
        referer = await client.post(
            REFRESH, headers={"Referer": "https://app.example.com/dashboard"}
        )
        assert referer.status_code == 200
        bad_referer = await client.post(
            REFRESH, headers={"Referer": "https://evil.example.com/dashboard"}
        )
        assert bad_referer.status_code == 403
        # Browsers send Origin: null from sandboxed or file contexts.
        null_origin = await client.post(REFRESH, headers={"Origin": "null"})
        assert null_origin.status_code == 403
        # Origin wins over Referer when both are present.
        mixed = await client.post(
            REFRESH,
            headers={
                "Origin": "https://evil.example.com",
                "Referer": "https://app.example.com/",
            },
        )
        assert mixed.status_code == 403
        # The check is for state-changing auth POSTs only.
        assert (
            await client.get(LOGIN, headers={"Origin": "https://evil.example.com"})
        ).status_code == 200


async def test_csrf_and_rate_headers_on_real_app(settings: Settings) -> None:
    app = create_real_app(
        settings=settings,
        readiness_checks={},
        rate_limiter=InMemoryRateLimiter(clock=lambda: 1_700_000_000.0),
    )
    transport = ASGITransport(app=app, client=("127.0.0.1", 12345))
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        forged = await client.post(LOGIN, json={}, headers={"Origin": "https://evil.example.com"})
        assert forged.status_code == 403
        assert forged.json()["error"]["code"] == "FORBIDDEN"

        allowed = await client.post(LOGIN, json={}, headers={"Origin": "http://localhost:4200"})
        assert allowed.status_code == 400

        refresh = await client.post(REFRESH, headers={"Origin": "http://localhost:4200"})
        assert refresh.status_code == 401
        assert refresh.headers["x-ratelimit-limit"] == "60"
        exposed = refresh.headers["access-control-expose-headers"].lower()
        assert "x-ratelimit-limit" in exposed
        assert "x-ratelimit-remaining" in exposed
        assert "retry-after" in exposed

        assert (await client.post(LOGOUT)).status_code == 200
        forged_logout = await client.post(LOGOUT, headers={"Origin": "https://evil.example.com"})
        assert forged_logout.status_code == 403


async def _chunks(parts: list[bytes]) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def test_chunked_oversized_body_is_rejected(settings: Settings) -> None:
    async with client_for(make_app(settings, limit_bytes=16)) as client:
        # No Content-Length: the stream itself is counted, chunk by chunk.
        response = await client.post(
            "/api/v1/areas",
            content=_chunks([b"x" * 10, b"y" * 10]),
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_chunked_normal_body_passes_intact(settings: Settings) -> None:
    async with client_for(make_app(settings, limit_bytes=64)) as client:
        response = await client.post(
            "/api/v1/areas",
            content=_chunks([b'{"name": ', b'"Lagos"}']),
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 200
        assert response.json()["body"] == '{"name": "Lagos"}'
        assert response.json()["contentLength"] == "17"


async def test_declared_oversized_body_is_rejected(settings: Settings) -> None:
    async with client_for(make_app(settings, limit_bytes=16)) as client:
        response = await client.post(
            "/api/v1/areas",
            content=b"x" * 17,
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_body_size_middleware_handles_disconnect() -> None:
    called = False
    sent: list[Message] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal called
        called = True

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/areas",
        "headers": [],
        "state": {},
    }
    await BodySizeLimitMiddleware(downstream, limit_bytes=16)(scope, receive, send)
    assert called is False
    assert sent == []


@pytest.mark.parametrize(
    ("headers", "peer", "trusted", "expected"),
    [
        ({}, "1.2.3.4", 0, "1.2.3.4"),
        # Untrusted: X-Forwarded-For is ignored entirely.
        ({"x-forwarded-for": "9.9.9.9"}, "1.2.3.4", 0, "1.2.3.4"),
        # One trusted proxy: the last entry is what it observed; the spoofed
        # prefix before it is ignored.
        ({"x-forwarded-for": "9.9.9.9, 5.6.7.8"}, "10.0.0.1", 1, "5.6.7.8"),
        ({"x-forwarded-for": "9.9.9.9, 5.6.7.8, 10.0.0.2"}, "10.0.0.1", 2, "5.6.7.8"),
        # Garbage in the selected position falls back to the peer.
        ({"x-forwarded-for": "not-an-ip"}, "1.2.3.4", 1, "1.2.3.4"),
        ({"x-forwarded-for": "999.1.1.1"}, "1.2.3.4", 1, "1.2.3.4"),
        # Fewer entries than trusted proxies: nothing trustworthy to select.
        ({"x-forwarded-for": "5.6.7.8"}, "1.2.3.4", 2, "1.2.3.4"),
        ({}, "1.2.3.4", 1, "1.2.3.4"),
        # IPv6 identities are the /64, so rotation inside it shares a bucket.
        ({"x-forwarded-for": "2001:db8:1:2::1"}, "10.0.0.1", 1, "2001:db8:1:2::/64"),
        ({"x-forwarded-for": "2001:db8:1:2:ffff::99"}, "10.0.0.1", 1, "2001:db8:1:2::/64"),
        ({}, "2001:db8:1:2::5", 0, "2001:db8:1:2::/64"),
        # IPv4-mapped IPv6 is the IPv4 address.
        ({"x-forwarded-for": "::ffff:1.2.3.4"}, "10.0.0.1", 1, "1.2.3.4"),
        # A non-IP peer (the ASGI test transport) is its own identity.
        ({}, "testclient", 0, "testclient"),
        ({"x-forwarded-for": "garbage"}, "testclient", 1, "testclient"),
        ({}, None, 0, "unknown"),
    ],
)
def test_client_ip_identity(
    headers: dict[str, str], peer: str | None, trusted: int, expected: str
) -> None:
    assert client_ip_identity(headers, peer, trusted) == expected


async def test_spoofed_forwarded_for_shares_the_real_bucket(settings: Settings) -> None:
    proxied = with_limits(settings, trusted_proxy_count=1, rate_limit_register_per_hour=1)
    async with client_for(make_app(proxied), "10.0.0.1") as client:
        first = await client.post(
            REGISTER,
            json={"email": "a@example.com"},
            headers={"X-Forwarded-For": "9.9.9.9, 5.6.7.8"},
        )
        assert first.status_code == 200
        # Changing the spoofed prefix does not mint a fresh bucket.
        second = await client.post(
            REGISTER,
            json={"email": "b@example.com"},
            headers={"X-Forwarded-For": "8.8.8.8, 5.6.7.8"},
        )
        assert second.status_code == 429
        # Garbage falls back to the peer bucket, distinct from 5.6.7.8.
        garbage = await client.post(
            REGISTER,
            json={"email": "c@example.com"},
            headers={"X-Forwarded-For": "garbage"},
        )
        assert garbage.status_code == 200
        garbage_again = await client.post(
            REGISTER,
            json={"email": "d@example.com"},
            headers={"X-Forwarded-For": "also-garbage"},
        )
        assert garbage_again.status_code == 429


async def test_ipv6_rotation_within_slash64_shares_bucket(settings: Settings) -> None:
    proxied = with_limits(settings, trusted_proxy_count=1, rate_limit_register_per_hour=1)
    async with client_for(make_app(proxied), "10.0.0.1") as client:
        first = await client.post(
            REGISTER,
            json={"email": "a@example.com"},
            headers={"X-Forwarded-For": "2001:db8:1:2::1"},
        )
        assert first.status_code == 200
        rotated = await client.post(
            REGISTER,
            json={"email": "b@example.com"},
            headers={"X-Forwarded-For": "2001:db8:1:2:ffff::99"},
        )
        assert rotated.status_code == 429
        other_network = await client.post(
            REGISTER,
            json={"email": "c@example.com"},
            headers={"X-Forwarded-For": "2001:db8:1:3::1"},
        )
        assert other_network.status_code == 200


class _RaisingPipeline:
    async def __aenter__(self) -> "_RaisingPipeline":
        raise ConnectionError("redis is down")

    async def __aexit__(self, *args: object) -> None:
        return None


class _RaisingRedis:
    def pipeline(self, transaction: bool = True) -> _RaisingPipeline:
        return _RaisingPipeline()


async def test_redis_failure_falls_back_to_in_process_limiting(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    limiter = RedisRateLimiter(settings, client=cast("redis_asyncio.Redis", _RaisingRedis()))
    with caplog.at_level(logging.WARNING, logger="app.rate_limit"):
        first = await limiter.check("login_ip", "1.2.3.4", 1, 60)
        second = await limiter.check("login_ip", "1.2.3.4", 1, 60)
    # Not fail-open: the fallback still enforces the limit in this process.
    assert first.allowed is True
    assert second.allowed is False
    assert second.retry_after_seconds > 0
    assert "rate_limit_backend_unavailable" in caplog.text


def test_redis_client_has_socket_timeouts(settings: Settings) -> None:
    configured = with_limits(settings, rate_limit_redis_timeout_seconds=0.25)
    limiter = RedisRateLimiter(configured)
    kwargs = limiter._client.connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] == 0.25
    assert kwargs["socket_connect_timeout"] == 0.25


async def test_in_memory_limiter_window_rollover() -> None:
    now = [1000.0]
    limiter = InMemoryRateLimiter(clock=lambda: now[0])
    assert (await limiter.check("bucket", "identity", 1, 60)).allowed is True
    denied = await limiter.check("bucket", "identity", 1, 60)
    assert denied.allowed is False
    assert denied.retry_after_seconds == 20
    now[0] += 21
    assert (await limiter.check("bucket", "identity", 1, 60)).allowed is True


async def test_analysis_submit_bucket_is_per_user_and_specific(settings: Settings) -> None:
    limited = with_limits(
        settings,
        rate_limit_default_per_minute=100,
        rate_limit_analysis_submit_per_hour=2,
    )
    token = create_access_token(limited, uuid.uuid4(), "user")
    other_token = create_access_token(limited, uuid.uuid4(), "user")
    async with client_for(make_app(limited)) as client:
        headers = {"Authorization": f"Bearer {token}"}
        first = await client.post("/api/v1/analyses", json={}, headers=headers)
        # The specific bucket is last, so its limit is the one reported.
        assert first.headers["x-ratelimit-limit"] == "2"
        assert (await client.post("/api/v1/analyses", json={}, headers=headers)).status_code == 200
        assert (await client.post("/api/v1/analyses", json={}, headers=headers)).status_code == 429
        # Reads and other users are unaffected by the submit bucket.
        assert (await client.get("/api/v1/analyses", headers=headers)).status_code == 200
        other = await client.post(
            "/api/v1/analyses",
            json={},
            headers={"Authorization": f"Bearer {other_token}"},
        )
        assert other.status_code == 200


async def test_cors_preflight_allows_the_request_id_header(settings: Settings) -> None:
    app = create_real_app(settings=settings, readiness_checks={})
    async with client_for(app) as client:
        response = await client.options(
            "/api/v1/areas",
            headers={
                "Origin": "http://localhost:4200",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,x-request-id",
            },
        )
    assert response.status_code == 200
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed
    assert "x-request-id" in allowed


async def test_monitoring_evaluate_bucket_is_per_user_and_specific(settings: Settings) -> None:
    limited = with_limits(
        settings,
        rate_limit_default_per_minute=100,
        rate_limit_monitoring_evaluate_per_hour=2,
    )
    token = create_access_token(limited, uuid.uuid4(), "user")
    other_token = create_access_token(limited, uuid.uuid4(), "user")
    path = f"/api/v1/monitoring-rules/{uuid.uuid4()}/evaluate"
    async with client_for(make_app(limited)) as client:
        headers = {"Authorization": f"Bearer {token}"}
        first = await client.post(path, headers=headers)
        # The specific bucket is last, so its limit is the one reported.
        # Counting happens in middleware, before route validation, so even
        # a rule ID that will 404 consumes the bucket.
        assert first.headers["x-ratelimit-limit"] == "2"
        assert (await client.post(path, headers=headers)).status_code == 200
        assert (await client.post(path, headers=headers)).status_code == 429
        # Rule reads and other users are unaffected by the evaluate bucket.
        assert (await client.get("/api/v1/monitoring-rules", headers=headers)).status_code == 200
        other = await client.post(path, headers={"Authorization": f"Bearer {other_token}"})
        assert other.status_code == 200
