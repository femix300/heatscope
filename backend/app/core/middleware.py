import hashlib
import ipaddress
import json
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from urllib.parse import parse_qsl, urlencode, urlparse

from starlette.datastructures import Headers
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.envelope import error_envelope
from app.core.errors import (
    AppError,
    ForbiddenError,
    PayloadTooLargeError,
    RateLimitedError,
    UnauthorizedError,
)
from app.core.logging import get_logger, request_id_var
from app.core.rate_limit import RateLimiter
from app.core.security import decode_access_token, hash_email

logger = get_logger("app.http")
_SENSITIVE_QUERY_PARAMS = frozenset(
    {
        "access_token",
        "api_key",
        "code",
        "email",
        "key",
        "password",
        "refresh_token",
        "secret",
        "token",
    }
)
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _error_response(
    scope: Scope, error: AppError, headers: dict[str, str] | None = None
) -> JSONResponse:
    state = scope.get("state") or {}
    request_id = state.get("request_id")
    return JSONResponse(
        status_code=error.http_status,
        content=error_envelope(error, request_id if isinstance(request_id, str) else None),
        headers=headers,
    )


async def _read_body(receive: Receive) -> bytes | None:
    """Buffer a request body, or return None if the client disconnected."""
    body = bytearray()
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return None
        if message["type"] != "http.request":
            continue
        body.extend(message.get("body", b""))
        if not message.get("more_body", False):
            return bytes(body)


def _replay_receive(body: bytes, receive: Receive) -> Receive:
    replayed = False

    async def replay() -> Message:
        nonlocal replayed
        if not replayed:
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}
        # Later reads go to the real stream so disconnects still surface.
        return await receive()

    return replay


class RequestIdMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: object, header_name: str) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.header_name = header_name

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get(self.header_name, "")
        request_id = incoming if _REQUEST_ID_PATTERN.match(incoming) else str(uuid.uuid4())
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers[self.header_name] = request_id
        return response


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: object, settings: Settings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.settings = settings

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if self.settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response


class BodySizeLimitMiddleware:
    """Count body bytes on the ASGI stream, not just Content-Length.

    Chunked transfer encoding carries no Content-Length, so trusting the
    header let an oversized body through to JSON parsing. The body is
    buffered up to the limit and replayed downstream intact.
    """

    def __init__(self, app: ASGIApp, limit_bytes: int) -> None:
        self.app = app
        self.limit_bytes = limit_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        content_length = Headers(scope=scope).get("content-length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError:
                declared_size = self.limit_bytes + 1
            if declared_size < 0 or declared_size > self.limit_bytes:
                await _error_response(scope, PayloadTooLargeError())(scope, receive, send)
                return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            body.extend(message.get("body", b""))
            if len(body) > self.limit_bytes:
                await _error_response(scope, PayloadTooLargeError())(scope, receive, send)
                return
            if not message.get("more_body", False):
                break
        # The replayed body has a known length even when it arrived chunked.
        headers = [
            (name, value)
            for name, value in scope["headers"]
            if name.lower() not in (b"content-length", b"transfer-encoding")
        ]
        headers.append((b"content-length", str(len(body)).encode()))
        await self.app({**scope, "headers": headers}, _replay_receive(bytes(body), receive), send)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: object, settings: Settings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.settings = settings

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        log = (
            logger.warning if duration_ms > self.settings.slow_request_threshold_ms else logger.info
        )
        log(
            "http_request_completed",
            extra={
                "event": "http_request_completed",
                "method": request.method,
                "path": request.url.path,
                "query": _redacted_query(request.url.query),
                "status": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response


def _redacted_query(query: str) -> str:
    if not query:
        return ""
    pairs = [
        (name, "redacted" if name.lower() in _SENSITIVE_QUERY_PARAMS else value)
        for name, value in parse_qsl(query, keep_blank_values=True)
    ]
    return urlencode(pairs)


def _normalised_origin(value: str, *, allow_path: bool) -> str | None:
    parsed = urlparse(value.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if parsed.username or parsed.password:
        return None
    if not allow_path and parsed.path not in ("", "/"):
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if parsed.scheme == "https" else 80
    suffix = f":{port}" if port is not None and port != default_port else ""
    return f"{parsed.scheme}://{host}{suffix}"


class CsrfOriginMiddleware:
    """Origin/Referer check on the cookie-authenticated auth endpoints.

    SameSite=Lax already keeps the refresh cookie off cross-site POSTs, but
    that protection disappears if COOKIE_SAMESITE=none is ever configured,
    and login CSRF does not need a cookie at all. A browser always sends
    Origin on POST, so an absent Origin and Referer means a non-browser
    client, which cannot be tricked into a forged request; those are
    allowed. A present but unlisted origin is rejected.
    """

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        prefix = settings.api_v1_prefix
        self._paths = {
            f"{prefix}/auth/login",
            f"{prefix}/auth/register",
            f"{prefix}/auth/refresh",
            f"{prefix}/auth/logout",
        }
        self._allowed_origins = {
            normalised
            for origin in settings.cors_allowed_origins
            if (normalised := _normalised_origin(origin, allow_path=True)) is not None
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] not in self._paths:
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        if origin is not None:
            candidate = _normalised_origin(origin, allow_path=False)
        elif referer is not None:
            candidate = _normalised_origin(referer, allow_path=True)
        else:
            candidate = None
        if (origin is not None or referer is not None) and candidate not in self._allowed_origins:
            logger.warning(
                "csrf_origin_rejected",
                extra={
                    "event": "csrf_origin_rejected",
                    "endpoint": scope["path"],
                    "origin": candidate or "invalid",
                },
            )
            error = ForbiddenError("Cross-origin request rejected.")
            await _error_response(scope, error)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _parse_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    candidate = value.strip()
    if candidate.startswith("[") and candidate.endswith("]"):
        candidate = candidate[1:-1]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def _ip_identity(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        # A single host commonly controls a whole /64 and can rotate through
        # it, so the /64 is the identity, not the individual address.
        network = ipaddress.ip_network(f"{address}/64", strict=False)
        return f"{network.network_address}/64"
    return str(address)


def client_ip_identity(
    headers: Mapping[str, str], peer_host: str | None, trusted_proxy_count: int
) -> str:
    """Rate-limit identity for a client, honouring trusted proxies only.

    With N trusted proxies, the entry N places from the end of
    X-Forwarded-For is the first address a trusted proxy observed; anything
    before it is client-supplied and ignored. A selected entry that is not
    a valid IP falls back to the peer address rather than becoming an
    attacker-chosen bucket key.
    """
    selected: str | None = None
    if trusted_proxy_count > 0:
        forwarded = headers.get("x-forwarded-for", "")
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if len(parts) >= trusted_proxy_count:
            selected = parts[-trusted_proxy_count]
    for value in (selected, peer_host):
        if value:
            address = _parse_ip(value)
            if address is not None:
                return _ip_identity(address)
    return peer_host or "unknown"


class RateLimitMiddleware:
    """Separate buckets per auth endpoint, plus the general API buckets.

    Login is limited per IP and per account (hashed normalised email, so
    Redis keys hold no PII); register and refresh have their own buckets so
    one endpoint's abuse cannot lock out another. Refresh is keyed by the
    hash of the presented token and also counts against the general
    unauthenticated IP bucket, since a fresh garbage cookie per request
    would otherwise mint a fresh bucket each time. Everything else under
    the API prefix counts against the general authenticated bucket when a
    valid access token is presented, and the unauthenticated IP bucket
    otherwise. Operational endpoints outside the prefix are not limited.
    """

    def __init__(self, app: ASGIApp, settings: Settings, rate_limiter: RateLimiter) -> None:
        self.app = app
        self.settings = settings
        self.rate_limiter = rate_limiter
        prefix = settings.api_v1_prefix
        self._login_path = f"{prefix}/auth/login"
        self._register_path = f"{prefix}/auth/register"
        self._refresh_path = f"{prefix}/auth/refresh"
        self._analyses_path = f"{prefix}/analyses"
        self._monitoring_rules_prefix = f"{prefix}/monitoring-rules/"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.settings.rate_limit_enabled:
            await self.app(scope, receive, send)
            return
        checks, receive = await self._checks(scope, receive)
        if checks is None:
            # Client disconnected while the login body was being read.
            return
        if not checks:
            await self.app(scope, receive, send)
            return
        decision = None
        for bucket, identity, limit, window_seconds in checks:
            decision = await self.rate_limiter.check(bucket, identity, limit, window_seconds)
            if not decision.allowed:
                logger.warning(
                    "rate_limit_exceeded",
                    extra={
                        "event": "rate_limit_exceeded",
                        "bucket": bucket,
                        "identity": identity,
                        "endpoint": scope["path"],
                        "method": scope["method"],
                        "limit": limit,
                        "retry_after_seconds": decision.retry_after_seconds,
                    },
                )
                error = RateLimitedError(retry_after_seconds=decision.retry_after_seconds)
                response = _error_response(
                    scope,
                    error,
                    headers={
                        "Retry-After": str(decision.retry_after_seconds),
                        "X-RateLimit-Limit": str(decision.limit),
                        "X-RateLimit-Remaining": "0",
                    },
                )
                await response(scope, receive, send)
                return
        assert decision is not None
        # The last check is the most specific bucket, so its numbers are the
        # ones the client should back off against.
        rate_headers = [
            (b"x-ratelimit-limit", str(decision.limit).encode()),
            (b"x-ratelimit-remaining", str(decision.remaining).encode()),
        ]

        async def send_with_rate_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in (b"x-ratelimit-limit", b"x-ratelimit-remaining")
                ]
                message = {**message, "headers": headers + rate_headers}
            await send(message)

        await self.app(scope, receive, send_with_rate_headers)

    async def _checks(
        self, scope: Scope, receive: Receive
    ) -> tuple[list[tuple[str, str, int, int]] | None, Receive]:
        settings = self.settings
        request = Request(scope)
        ip_identity = client_ip_identity(
            request.headers,
            request.client.host if request.client else None,
            settings.trusted_proxy_count,
        )
        path = scope["path"]
        if scope["method"] == "POST" and path == self._login_path:
            body = await _read_body(receive)
            if body is None:
                return None, receive
            checks = [
                ("login_ip", ip_identity, settings.rate_limit_login_ip_per_minute, 60),
            ]
            account_identity = _login_account_identity(body)
            if account_identity is not None:
                checks.append(
                    (
                        "login_account",
                        account_identity,
                        settings.rate_limit_login_account_per_15_minutes,
                        15 * 60,
                    )
                )
            return checks, _replay_receive(body, receive)
        if scope["method"] == "POST" and path == self._register_path:
            return [
                ("register_ip", ip_identity, settings.rate_limit_register_per_hour, 3600)
            ], receive
        if scope["method"] == "POST" and path == self._refresh_path:
            checks = [
                (
                    "general_ip",
                    ip_identity,
                    settings.rate_limit_unauthenticated_per_minute,
                    60,
                )
            ]
            refresh_token = request.cookies.get(settings.refresh_cookie_name)
            if refresh_token:
                checks.append(
                    (
                        "refresh",
                        hashlib.sha256(refresh_token.encode()).hexdigest(),
                        settings.rate_limit_refresh_per_hour,
                        3600,
                    )
                )
            return checks, receive
        prefix = settings.api_v1_prefix
        if path == prefix or path.startswith(f"{prefix}/"):
            user_id = self._authenticated_user_id(request)
            if user_id is not None:
                checks = [("general_user", user_id, settings.rate_limit_default_per_minute, 60)]
                if scope["method"] == "POST" and path == self._analyses_path:
                    # Submission is the expensive operation; it gets its own
                    # hourly bucket on top of the general one. The specific
                    # bucket is last so its headers are the ones reported.
                    checks.append(
                        (
                            "analysis_submit",
                            user_id,
                            settings.rate_limit_analysis_submit_per_hour,
                            3600,
                        )
                    )
                if (
                    scope["method"] == "POST"
                    and path.startswith(self._monitoring_rules_prefix)
                    and path.endswith("/evaluate")
                ):
                    # Manual evaluation fetches weather data like a
                    # submission, so it gets the same style of hourly bucket.
                    checks.append(
                        (
                            "monitoring_evaluate",
                            user_id,
                            settings.rate_limit_monitoring_evaluate_per_hour,
                            3600,
                        )
                    )
                return checks, receive
            return [
                (
                    "general_ip",
                    ip_identity,
                    settings.rate_limit_unauthenticated_per_minute,
                    60,
                )
            ], receive
        return [], receive

    def _authenticated_user_id(self, request: Request) -> str | None:
        authorization = request.headers.get("authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        try:
            claims = decode_access_token(self.settings, token.strip())
        except UnauthorizedError:
            return None
        return str(claims.user_id)


def _login_account_identity(body: bytes) -> str | None:
    try:
        payload = json.loads(body)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    email = payload.get("email")
    if not isinstance(email, str) or not email.strip():
        return None
    return hash_email(email)
