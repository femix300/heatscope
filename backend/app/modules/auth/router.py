from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.dependencies import require_json_content_type
from app.core.envelope import (
    Envelope,
    error_response,
    forbidden_response,
    internal_error_response,
    payload_too_large_response,
    rate_limited_response,
    success_envelope,
    unauthorized_response,
    unsupported_media_type_response,
    validation_response,
)
from app.core.middleware import client_ip_identity
from app.modules.auth.dependencies import AuthServiceDep, CurrentUser, SettingsDep
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    AuthResponse,
    LoginRequest,
    LogoutResponse,
    RegisterRequest,
    UserResponse,
)
from app.modules.auth.service import AuthResult

router = APIRouter(prefix="/auth", tags=["auth"])

_REFRESH_COOKIE_HEADER = {
    "Set-Cookie": {
        "schema": {"type": "string"},
        "description": (
            "HttpOnly refresh cookie (default name heatscope_refresh), scoped to "
            "the auth path. The refresh token never appears in a response body."
        ),
    }
}


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


def _auth_body(result: AuthResult, settings: Settings) -> dict[str, Any]:
    body = AuthResponse(
        access_token=result.access_token,
        expires_in_seconds=settings.access_token_expire_minutes * 60,
        user=_user_response(result.user),
    )
    return body.model_dump(by_alias=True, mode="json")


def _set_refresh_cookie(response: Response, result: AuthResult, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=result.refresh_token,
        max_age=max(int((result.refresh_expires_at - datetime.now(UTC)).total_seconds()), 0),
        path=f"{settings.api_v1_prefix}/auth",
        domain=settings.cookie_domain,
        secure=settings.cookie_secure or settings.is_production,
        httponly=True,
        samesite=settings.cookie_samesite.value,
    )


@router.post(
    "/register",
    status_code=201,
    summary="Register a new account",
    description=(
        "Creates the account and returns it. No token is issued: log in next. "
        "There is no Location header because the only user URL, /auth/me, "
        "needs a token registration does not issue."
    ),
    response_model=Envelope[UserResponse],
    dependencies=[Depends(require_json_content_type)],
    responses={
        201: {
            "model": Envelope[UserResponse],
            "description": "Account created.",
        },
        400: validation_response(
            "VALIDATION_ERROR: invalid fields, a password under the minimum "
            "length, or a common password."
        ),
        403: forbidden_response("FORBIDDEN: cross-origin request rejected."),
        409: error_response("CONFLICT: an account with this email already exists."),
        413: payload_too_large_response(),
        415: unsupported_media_type_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def register(payload: RegisterRequest, service: AuthServiceDep) -> JSONResponse:
    user = await service.register(payload.email, payload.password, payload.display_name)
    data = _user_response(user).model_dump(by_alias=True, mode="json")
    return JSONResponse(status_code=201, content=success_envelope(data))


@router.post(
    "/login",
    summary="Log in with email and password",
    description=(
        "Returns a short-lived access token and sets the HttpOnly refresh "
        "cookie. Failure is deliberately generic: it does not say whether "
        "the email or the password was wrong."
    ),
    response_model=Envelope[AuthResponse],
    dependencies=[Depends(require_json_content_type)],
    responses={
        200: {
            "model": Envelope[AuthResponse],
            "description": "Logged in; refresh cookie set.",
            "headers": _REFRESH_COOKIE_HEADER,
        },
        400: validation_response(),
        401: unauthorized_response("INVALID_CREDENTIALS: email or password is incorrect."),
        403: forbidden_response("FORBIDDEN: cross-origin request rejected."),
        413: payload_too_large_response(),
        415: unsupported_media_type_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def login(
    payload: LoginRequest, request: Request, service: AuthServiceDep, settings: SettingsDep
) -> JSONResponse:
    # Same identity the rate limiter uses, so failure logs and limit hits
    # for one client correlate.
    client_ip = client_ip_identity(
        request.headers,
        request.client.host if request.client else None,
        settings.trusted_proxy_count,
    )
    result = await service.login(payload.email, payload.password, client_ip=client_ip)
    response = JSONResponse(
        content=success_envelope(_auth_body(result, settings)),
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(response, result, settings)
    return response


@router.get(
    "/me",
    summary="Get the current user",
    description="Requires the Bearer access token.",
    response_model=Envelope[UserResponse],
    responses={
        200: {"model": Envelope[UserResponse], "description": "The current user."},
        401: unauthorized_response("UNAUTHORIZED: access token missing, invalid, or expired."),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def me(current_user: CurrentUser) -> JSONResponse:
    data = _user_response(current_user).model_dump(by_alias=True, mode="json")
    return JSONResponse(content=success_envelope(data))


@router.post(
    "/refresh",
    summary="Rotate the refresh token and issue a new access token",
    description=(
        "Cookie-authenticated: reads the HttpOnly refresh cookie set by login "
        "(default name heatscope_refresh), rotates it, and returns a new "
        "access token. No request body and no Bearer token. Reusing an "
        "already-rotated refresh token revokes the whole session family."
    ),
    response_model=Envelope[AuthResponse],
    responses={
        200: {
            "model": Envelope[AuthResponse],
            "description": "New access token; rotated refresh cookie set.",
            "headers": _REFRESH_COOKIE_HEADER,
        },
        401: unauthorized_response(
            "UNAUTHORIZED: refresh cookie missing, invalid, expired, or reused."
        ),
        403: forbidden_response("FORBIDDEN: cross-origin request rejected."),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def refresh(request: Request, service: AuthServiceDep, settings: SettingsDep) -> JSONResponse:
    result = await service.refresh(request.cookies.get(settings.refresh_cookie_name))
    response = JSONResponse(
        content=success_envelope(_auth_body(result, settings)),
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(response, result, settings)
    return response


@router.post(
    "/logout",
    summary="Log out and revoke the refresh session",
    description=(
        "Cookie-authenticated: revokes the refresh session named by the "
        "HttpOnly refresh cookie and clears the cookie. Idempotent: a "
        "missing or unknown cookie still returns 200 with the same "
        "confirmation message. No request body."
    ),
    response_model=Envelope[LogoutResponse],
    responses={
        200: {
            "model": Envelope[LogoutResponse],
            "description": "Logged out; refresh cookie cleared.",
            "headers": _REFRESH_COOKIE_HEADER,
        },
        403: forbidden_response("FORBIDDEN: cross-origin request rejected."),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def logout(request: Request, service: AuthServiceDep, settings: SettingsDep) -> JSONResponse:
    await service.logout(request.cookies.get(settings.refresh_cookie_name))
    response = JSONResponse(
        content=success_envelope(
            LogoutResponse(message="Logged out successfully.").model_dump(by_alias=True)
        ),
        headers={"Cache-Control": "no-store"},
    )
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=f"{settings.api_v1_prefix}/auth",
        domain=settings.cookie_domain,
        secure=settings.cookie_secure or settings.is_production,
        httponly=True,
        samesite=settings.cookie_samesite.value,
    )
    return response
