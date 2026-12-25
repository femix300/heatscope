from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.envelope import success_envelope
from app.modules.auth.dependencies import AuthServiceDep, CurrentUser, SettingsDep
from app.modules.auth.models import User
from app.modules.auth.schemas import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    UserResponse,
)
from app.modules.auth.service import AuthResult

router = APIRouter(prefix="/auth", tags=["auth"])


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


@router.post("/register", status_code=201, summary="Register a new account")
async def register(
    payload: RegisterRequest, service: AuthServiceDep, settings: SettingsDep
) -> JSONResponse:
    user = await service.register(payload.email, payload.password, payload.display_name)
    data = _user_response(user).model_dump(by_alias=True, mode="json")
    return JSONResponse(
        status_code=201,
        content=success_envelope(data),
        headers={"Location": f"{settings.api_v1_prefix}/auth/me"},
    )


@router.post("/login", summary="Log in with email and password")
async def login(
    payload: LoginRequest, service: AuthServiceDep, settings: SettingsDep
) -> JSONResponse:
    result = await service.login(payload.email, payload.password)
    response = JSONResponse(
        content=success_envelope(_auth_body(result, settings)),
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(response, result, settings)
    return response


@router.get("/me", summary="Get the current user")
async def me(current_user: CurrentUser) -> JSONResponse:
    data = _user_response(current_user).model_dump(by_alias=True, mode="json")
    return JSONResponse(content=success_envelope(data))


@router.post("/refresh", summary="Rotate the refresh token and issue a new access token")
async def refresh(request: Request, service: AuthServiceDep, settings: SettingsDep) -> JSONResponse:
    result = await service.refresh(request.cookies.get(settings.refresh_cookie_name))
    response = JSONResponse(
        content=success_envelope(_auth_body(result, settings)),
        headers={"Cache-Control": "no-store"},
    )
    _set_refresh_cookie(response, result, settings)
    return response


@router.post("/logout", status_code=204, summary="Log out and revoke the refresh session")
async def logout(request: Request, service: AuthServiceDep, settings: SettingsDep) -> Response:
    await service.logout(request.cookies.get(settings.refresh_cookie_name))
    response = Response(status_code=204)
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=f"{settings.api_v1_prefix}/auth",
        domain=settings.cookie_domain,
        secure=settings.cookie_secure or settings.is_production,
        httponly=True,
        samesite=settings.cookie_samesite.value,
    )
    return response
