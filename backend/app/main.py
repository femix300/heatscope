import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any

import redis.asyncio as redis_asyncio
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import Settings, get_settings
from app.core.envelope import error_envelope
from app.core.errors import (
    AppError,
    ConflictError,
    ErrorDetail,
    InternalAppError,
    NotFoundError,
    ValidationAppError,
)
from app.core.logging import configure_logging, get_logger
from app.core.middleware import (
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    RequestIdMiddleware,
    RequestLoggingMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.rate_limit import RateLimiter, RedisRateLimiter
from app.core.security import BoundedPasswordHasher, PasswordHashing
from app.db.session import create_engine, create_session_factory
from app.modules.areas.router import router as areas_router
from app.modules.auth.router import router as auth_router

logger = get_logger("app.main")
ReadinessCheck = Callable[[], Awaitable[bool]]


def create_app(
    settings: Settings | None = None,
    readiness_checks: Mapping[str, ReadinessCheck] | None = None,
    rate_limiter: RateLimiter | None = None,
    password_hasher: PasswordHashing | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings)
    engine = create_engine(resolved_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await engine.dispose()

    app = FastAPI(title=resolved_settings.app_name, lifespan=lifespan)
    app.state.settings = resolved_settings
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.rate_limiter = rate_limiter or RedisRateLimiter(resolved_settings)
    # One hasher per worker so the hashing concurrency bound is shared across
    # requests instead of resetting per request.
    app.state.password_hasher = password_hasher or BoundedPasswordHasher()
    app.state.readiness_checks = (
        dict(readiness_checks)
        if readiness_checks is not None
        else _default_readiness_checks(app, resolved_settings)
    )

    _install_middleware(app, resolved_settings)
    _install_exception_handlers(app)
    _install_operational_routes(app)
    api_router = APIRouter()
    api_router.include_router(auth_router)
    api_router.include_router(areas_router)
    app.include_router(api_router, prefix=resolved_settings.api_v1_prefix)
    return app


def _install_middleware(app: FastAPI, settings: Settings) -> None:
    # Starlette runs the last added middleware first; add in reverse documented order.
    app.add_middleware(BodySizeLimitMiddleware, limit_bytes=settings.request_body_limit_bytes)
    app.add_middleware(RateLimitMiddleware, settings=settings)
    app.add_middleware(RequestLoggingMiddleware, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-API-Key"],
    )
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)
    app.add_middleware(RequestIdMiddleware, header_name=settings.request_id_header)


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
    return JSONResponse(
        status_code=error.http_status,
        content=error_envelope(error, _request_id(request)),
        headers=headers,
    )


async def _handle_integrity_error(request: Request, exception: Exception) -> JSONResponse:
    # Defense in depth: services translate the integrity errors they expect,
    # so one reaching here is logged with its traceback rather than masked,
    # and the client gets the catalogue conflict without database detail.
    # Conflict, not validation: the request already passed validation, so
    # what failed is its fit with stored state and constraints.
    logger.error(
        "integrity_error",
        exc_info=exception,
        extra={"event": "integrity_error", "path": request.url.path},
    )
    error = ConflictError()
    return JSONResponse(
        status_code=error.http_status,
        content=error_envelope(error, _request_id(request)),
    )


async def _handle_validation_error(request: Request, exception: Exception) -> JSONResponse:
    details: list[ErrorDetail] = []
    if isinstance(exception, RequestValidationError):
        for issue in exception.errors():
            location = [str(part) for part in issue["loc"] if part != "body"]
            details.append(ErrorDetail(field=".".join(location) or "body", issue=str(issue["msg"])))
    error = ValidationAppError(details=details)
    return JSONResponse(
        status_code=error.http_status,
        content=error_envelope(error, _request_id(request)),
    )


async def _handle_http_exception(request: Request, exception: Exception) -> JSONResponse:
    if isinstance(exception, StarletteHTTPException) and exception.status_code == 404:
        error: AppError = NotFoundError()
        return JSONResponse(
            status_code=error.http_status,
            content=error_envelope(error, _request_id(request)),
        )
    status_code = exception.status_code if isinstance(exception, StarletteHTTPException) else 500
    internal = InternalAppError()
    return JSONResponse(
        status_code=status_code,
        content=error_envelope(internal, _request_id(request)),
    )


async def _handle_unhandled_exception(request: Request, exception: Exception) -> JSONResponse:
    logger.error(
        "unhandled_exception",
        exc_info=exception,
        extra={"event": "unhandled_exception", "path": request.url.path},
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
