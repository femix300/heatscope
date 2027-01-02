import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any

import redis.asyncio as redis_asyncio
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware

from app.core.config import Settings, get_settings
from app.core.envelope import error_envelope
from app.core.errors import (
    AppError,
    ConflictError,
    ErrorDetail,
    InternalAppError,
    MethodNotAllowedError,
    NotFoundError,
    ValidationAppError,
)
from app.core.logging import configure_logging, get_logger
from app.core.middleware import (
    BodySizeLimitMiddleware,
    CsrfOriginMiddleware,
    RateLimitMiddleware,
    RequestIdMiddleware,
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.rate_limit import RateLimiter, RedisRateLimiter
from app.core.security import BoundedPasswordHasher, PasswordHashing
from app.db.session import create_engine, create_session_factory
from app.modules.analyses.router import router as analyses_router
from app.modules.api_keys.router import router as api_keys_router
from app.modules.areas.router import router as areas_router
from app.modules.auth.router import router as auth_router
from app.modules.monitoring.router import alerts_router, rules_router
from app.workers.celery_app import create_celery_app

logger = get_logger("app.main")
ReadinessCheck = Callable[[], Awaitable[bool]]


def create_app(
    settings: Settings | None = None,
    readiness_checks: Mapping[str, ReadinessCheck] | None = None,
    rate_limiter: RateLimiter | None = None,
    password_hasher: PasswordHashing | None = None,
    analysis_enqueue: Callable[[Any], None] | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings)
    engine = create_engine(resolved_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        version="1.0.0",
        description=(
            "Urban heat intelligence API. Business endpoints return one "
            "envelope: success with data and meta, or success false with a "
            "catalogue error code and meta. Validation failures are 400 "
            "VALIDATION_ERROR with field details, never 422."
        ),
        openapi_tags=[
            {"name": "auth", "description": "Accounts, login, and refresh sessions."},
            {"name": "areas", "description": "User-owned study areas."},
            {
                "name": "analyses",
                "description": "Async heat analyses: submit, poll, and fetch results.",
            },
            {
                "name": "monitoring",
                "description": "Monitoring rules and threshold alerts.",
            },
            {
                "name": "api-keys",
                "description": ("Read-only API keys for the analysis read endpoints and export."),
            },
        ],
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.rate_limiter = rate_limiter or RedisRateLimiter(resolved_settings)
    # One hasher per worker so the hashing concurrency bound is shared across
    # requests instead of resetting per request.
    app.state.password_hasher = password_hasher or BoundedPasswordHasher()
    app.state.celery_app = create_celery_app(resolved_settings)
    # Tests inject a recording enqueue so submission never needs a broker.
    app.state.analysis_enqueue = analysis_enqueue
    app.state.readiness_checks = (
        dict(readiness_checks)
        if readiness_checks is not None
        else _default_readiness_checks(app, resolved_settings)
    )

    _install_middleware(app, resolved_settings, app.state.rate_limiter)
    _install_exception_handlers(app)
    _install_operational_routes(app)
    api_router = APIRouter()
    api_router.include_router(auth_router)
    api_router.include_router(areas_router)
    api_router.include_router(analyses_router)
    api_router.include_router(rules_router)
    api_router.include_router(alerts_router)
    api_router.include_router(api_keys_router)
    app.include_router(api_router, prefix=resolved_settings.api_v1_prefix)
    _install_openapi(app, resolved_settings)
    return app


def _install_openapi(app: FastAPI, settings: Settings) -> None:
    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema is not None:
            return app.openapi_schema
        schema = get_openapi(
            title=settings.app_name,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=app.openapi_tags,
        )
        # FastAPI advertises a 422 for every validated endpoint, but the
        # central handler turns validation failures into 400
        # VALIDATION_ERROR, so 422 is a status this API never returns.
        for path_item in schema.get("paths", {}).values():
            for operation in path_item.values():
                if isinstance(operation, dict):
                    operation.get("responses", {}).pop("422", None)
                    # Read endpoints accept a bearer token or an API key.
                    # FastAPI merges the dependency schemes (an AND) with
                    # the route's openapi_extra alternatives (an OR), which
                    # duplicates each scheme; dedupe keeps the OR list.
                    security = operation.get("security")
                    if isinstance(security, list):
                        deduped: list[dict[str, Any]] = []
                        for requirement in security:
                            if requirement not in deduped:
                                deduped.append(requirement)
                        operation["security"] = deduped
        components = schema.get("components", {}).get("schemas", {})
        components.pop("HTTPValidationError", None)
        components.pop("ValidationError", None)
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]


def _install_middleware(app: FastAPI, settings: Settings, rate_limiter: RateLimiter) -> None:
    # Starlette runs the last added middleware first; add in reverse documented order.
    # Body size runs before CSRF and rate limiting so neither parses or counts
    # an oversized body, and CSRF runs before rate limiting so a forged
    # cross-origin request cannot consume the victim's bucket.
    app.add_middleware(RateLimitMiddleware, settings=settings, rate_limiter=rate_limiter)
    app.add_middleware(CsrfOriginMiddleware, settings=settings)
    app.add_middleware(BodySizeLimitMiddleware, limit_bytes=settings.request_body_limit_bytes)
    app.add_middleware(RequestLoggingMiddleware, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "If-None-Match",
            "X-API-Key",
            settings.request_id_header,
        ],
        expose_headers=[
            "Retry-After",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "ETag",
            settings.request_id_header,
        ],
    )
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)
    app.add_middleware(RequestIdMiddleware, header_name=settings.request_id_header)
    # Added last, so it runs first: result heatmaps are the large payloads,
    # and compressing at the edge covers every response over the threshold
    # without handlers opting in one by one.
    app.add_middleware(GZipMiddleware, minimum_size=1024)


def _install_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(IntegrityError, _handle_integrity_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(Exception, _handle_unhandled_exception)


def _request_id(request: Request) -> str | None:
    value = getattr(request.state, "request_id", None)
    return value if isinstance(value, str) else None


async def _handle_app_error(request: Request, exception: Exception) -> JSONResponse:
    error = exception if isinstance(exception, AppError) else InternalAppError()
    headers = {}
    retry_after = getattr(error, "retry_after_seconds", None)
    if isinstance(retry_after, int):
        headers["Retry-After"] = str(retry_after)
    if error.http_status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(
        status_code=error.http_status,
        content=error_envelope(error, _request_id(request)),
        headers=headers,
    )


async def _handle_integrity_error(request: Request, exception: Exception) -> JSONResponse:
    # Defense in depth: services translate the integrity errors they expect,
    # so one reaching here is logged rather than masked, and the client gets
    # the catalogue conflict without database detail. Only the exception
    # type and request context are logged: str(exc) on a SQLAlchemy error
    # carries the bound parameters, and the logging formatter drops the
    # message for the same reason. Conflict, not validation: the request
    # already passed validation, so what failed is its fit with stored
    # state and constraints.
    logger.error(
        "integrity_error",
        exc_info=exception,
        extra={
            "event": "integrity_error",
            "exception_type": type(exception).__name__,
            "method": request.method,
            "path": request.url.path,
        },
    )
    error = ConflictError()
    return JSONResponse(
        status_code=error.http_status,
        content=error_envelope(error, _request_id(request)),
    )


_LOCATION_SEGMENTS = frozenset({"body", "query", "path", "header", "cookie"})


def _validation_field(issue: Mapping[str, Any]) -> str:
    # Clients see the field they sent, not where FastAPI found it: page, not
    # query.page. Malformed JSON reports a byte offset as its location, so
    # it is named for the body as a whole.
    if issue.get("type") == "json_invalid":
        return "body"
    location = [str(part) for part in issue.get("loc", ())]
    if location and location[0] in _LOCATION_SEGMENTS:
        remainder = location[1:]
        return ".".join(remainder) if remainder else location[0]
    return ".".join(location) or "body"


def _validation_issue(issue: Mapping[str, Any]) -> str:
    # Normalised wording: raw Pydantic messages are an implementation detail
    # and leak library phrasing into the contract. Custom validator messages
    # are ours, so those pass through without the library prefix.
    issue_type = str(issue.get("type", ""))
    context: Mapping[str, Any] = issue.get("ctx") or {}
    message = str(issue.get("msg", ""))
    match issue_type:
        case "missing":
            return "This field is required."
        case "extra_forbidden":
            return "Unknown field."
        case "json_invalid":
            return "Request body must be valid JSON."
        case "string_type":
            return "Must be a string."
        case "string_too_short" | "too_short":
            return f"Must be at least {context.get('min_length')} characters."
        case "string_too_long" | "too_long":
            return f"Must be at most {context.get('max_length')} characters."
        case "int_parsing" | "int_type":
            return "Must be an integer."
        case "float_parsing" | "float_type":
            return "Must be a number."
        case "bool_parsing" | "bool_type":
            return "Must be a boolean."
        case "uuid_parsing":
            return "Must be a valid UUID."
        case "date_parsing" | "date_type":
            return "Must be a date in YYYY-MM-DD format."
        case "dict_type" | "model_attributes_type" | "model_type":
            return "Must be an object."
        case "list_type":
            return "Must be a list."
        case "literal_error":
            return f"Value must be {context.get('expected')}."
        case "greater_than_equal":
            return f"Must be at least {context.get('ge')}."
        case "less_than_equal":
            return f"Must be at most {context.get('le')}."
        case "greater_than":
            return f"Must be greater than {context.get('gt')}."
        case "less_than":
            return f"Must be less than {context.get('lt')}."
        case "enum":
            return "Must be one of the allowed values."
        case "value_error":
            if message.startswith("value is not a valid email address"):
                return "Must be a valid email address."
            return message.removeprefix("Value error, ")
        case _:
            return "Invalid value."


async def _handle_validation_error(request: Request, exception: Exception) -> JSONResponse:
    details: list[ErrorDetail] = []
    if isinstance(exception, RequestValidationError):
        details = [
            ErrorDetail(field=_validation_field(issue), issue=_validation_issue(issue))
            for issue in exception.errors()
        ]
    error = ValidationAppError(details=details)
    return JSONResponse(
        status_code=error.http_status,
        content=error_envelope(error, _request_id(request)),
    )


async def _handle_http_exception(request: Request, exception: Exception) -> JSONResponse:
    if isinstance(exception, StarletteHTTPException) and exception.status_code in (404, 405):
        error: AppError = (
            NotFoundError() if exception.status_code == 404 else MethodNotAllowedError()
        )
        headers = dict(exception.headers or {})
        if exception.status_code == 405:
            # Starlette's Allow names only the first partially matching
            # route, which understates a path served by several routes, so
            # rebuild it from the documented paths for this URL.
            allowed: set[str] = set()
            try:
                paths = request.app.openapi().get("paths", {})
            except Exception:
                paths = {}
            for template, path_item in paths.items():
                pattern = re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(template))
                if re.fullmatch(pattern, request.url.path):
                    allowed.update(method.upper() for method in path_item)
            if "GET" in allowed:
                allowed.add("HEAD")
            if allowed:
                headers["Allow"] = ", ".join(sorted(allowed))
        return JSONResponse(
            status_code=error.http_status,
            content=error_envelope(error, _request_id(request)),
            headers=headers,
        )
    status_code = exception.status_code if isinstance(exception, StarletteHTTPException) else 500
    internal = InternalAppError()
    return JSONResponse(
        status_code=status_code,
        content=error_envelope(internal, _request_id(request)),
    )


async def _handle_unhandled_exception(request: Request, exception: Exception) -> JSONResponse:
    # Type and context only, never str(exception): see _handle_integrity_error.
    logger.error(
        "unhandled_exception",
        exc_info=exception,
        extra={
            "event": "unhandled_exception",
            "exception_type": type(exception).__name__,
            "method": request.method,
            "path": request.url.path,
        },
    )
    error = InternalAppError()
    return JSONResponse(
        status_code=error.http_status,
        content=error_envelope(error, _request_id(request)),
    )


def _install_operational_routes(app: FastAPI) -> None:
    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request) -> JSONResponse:
        checks: Mapping[str, ReadinessCheck] = request.app.state.readiness_checks
        results: dict[str, str] = {}
        for name, check in checks.items():
            results[name] = "ok" if await _run_readiness_check(check) else "error"
        ready = all(status == "ok" for status in results.values())
        return JSONResponse(
            status_code=200 if ready else 503,
            content={"ok": ready, "checks": results},
        )


async def _run_readiness_check(check: ReadinessCheck) -> bool:
    try:
        return await asyncio.wait_for(check(), timeout=2.0)
    except Exception:
        return False


def _default_readiness_checks(app: FastAPI, settings: Settings) -> dict[str, ReadinessCheck]:
    async def check_database() -> bool:
        async with app.state.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True

    async def check_redis() -> bool:
        client: Any = redis_asyncio.from_url(settings.redis_url)
        try:
            return bool(await client.ping())
        finally:
            await client.aclose()

    return {"database": check_database, "redis": check_redis}
