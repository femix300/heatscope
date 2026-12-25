from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.db.session import SqlAlchemyUnitOfWork, get_db_session
from app.modules.auth.models import User
from app.modules.auth.repository import (
    SqlAlchemyRefreshSessionRepository,
    SqlAlchemyUserRepository,
)
from app.modules.auth.service import AuthService


def get_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_auth_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> AuthService:
    password_hasher: security.PasswordHashing = request.app.state.password_hasher
    return AuthService(
        users=SqlAlchemyUserRepository(session),
        sessions=SqlAlchemyRefreshSessionRepository(session),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        settings=get_settings(request),
        password_hasher=password_hasher,
    )


async def get_current_user(
    request: Request,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> User:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise UnauthorizedError()
    claims = security.decode_access_token(get_settings(request), token)
    return await service.get_current_user(claims.user_id)


CurrentUser = Annotated[User, Depends(get_current_user)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
