import re
import time
import uuid
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qsl, urlencode

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import Settings
from app.core.envelope import error_envelope
from app.core.errors import PayloadTooLargeError, RateLimitedError
from app.core.logging import get_logger, request_id_var

logger = get_logger("app.http")
_SENSITIVE_QUERY_PARAMS = frozenset({"token", "access_token", "api_key", "key", "password"})
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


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


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: object, limit_bytes: int) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.limit_bytes = limit_bytes

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError:
                declared_size = self.limit_bytes + 1
            if declared_size > self.limit_bytes:
                error = PayloadTooLargeError()
                return JSONResponse(
                    status_code=error.http_status,
                    content=error_envelope(error, getattr(request.state, "request_id", None)),
                )
        return await call_next(request)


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


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Auth bucket per IP. General buckets land with the endpoints they protect."""

    def __init__(self, app: object, settings: Settings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self.settings = settings
        self._auth_paths = {
            f"{settings.api_v1_prefix}/auth/login",
            f"{settings.api_v1_prefix}/auth/register",
        }

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if (
            not self.settings.rate_limit_enabled
            or request.method != "POST"
            or request.url.path not in self._auth_paths
        ):
            return await call_next(request)
        limiter = request.app.state.rate_limiter
        decision = await limiter.check(
            "auth",
            _client_ip(request, self.settings.trusted_proxy_count),
            self.settings.rate_limit_auth_per_minute,
            60,
        )
        if not decision.allowed:
            error = RateLimitedError(retry_after_seconds=decision.retry_after_seconds)
            return JSONResponse(
                status_code=error.http_status,
                content=error_envelope(error, getattr(request.state, "request_id", None)),
                headers={
                    "Retry-After": str(decision.retry_after_seconds),
                    "X-RateLimit-Limit": str(decision.limit),
                    "X-RateLimit-Remaining": "0",
                },
            )
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(decision.limit)
        response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
        return response


def _client_ip(request: Request, trusted_proxy_count: int) -> str:
    if trusted_proxy_count > 0:
        forwarded = request.headers.get("x-forwarded-for", "")
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if len(parts) >= trusted_proxy_count:
            return parts[-trusted_proxy_count]
    return request.client.host if request.client else "unknown"
