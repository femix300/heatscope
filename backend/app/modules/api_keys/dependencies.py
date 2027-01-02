from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ErrorDetail, UnauthorizedError, ValidationAppError
from app.core.security import decode_access_token
from app.db.session import SqlAlchemyUnitOfWork, get_db_session
from app.modules.api_keys.repository import SqlAlchemyApiKeyRepository
from app.modules.api_keys.service import ApiKeyConfig, ApiKeyService
from app.modules.auth.dependencies import bearer_scheme, get_auth_service, get_settings
from app.modules.auth.models import User
from app.modules.auth.service import AuthService

# auto_error stays off so a missing header falls back to the bearer token
# and a malformed key reaches our handler as the envelope 401, not
# FastAPI's bare 403.
api_key_scheme = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    scheme_name="ApiKeyAuth",
    description=(
        "API key created under /api-keys, sent as X-API-Key: hs_live_... "
        "Read-only: accepted only on the analysis read endpoints and the "
        "analysis export, never for writes or key management."
    ),
)


def get_api_key_service(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ApiKeyService:
    return ApiKeyService(
        api_keys=SqlAlchemyApiKeyRepository(session),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        config=ApiKeyConfig.from_settings(get_settings(request)),
    )


async def get_read_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    api_key: Annotated[str | None, Depends(api_key_scheme)],
    auth_service: Annotated[AuthService, Depends(get_auth_service)],
    api_key_service: Annotated[ApiKeyService, Depends(get_api_key_service)],
) -> User:
    if api_key is not None:
        if request.headers.get("authorization") is not None:
            # One credential per request: accepting both would leave which
            # identity acted ambiguous in logs and audits.
            raise ValidationAppError(
                details=[
                    ErrorDetail(
                        field="X-API-Key",
                        issue="Send either a bearer token or an API key, not both.",
                    )
                ]
            )
        return await api_key_service.authenticate(api_key)
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError()
    claims = decode_access_token(get_settings(request), credentials.credentials)
    return await auth_service.get_current_user(claims.user_id)


ReadCurrentUser = Annotated[User, Depends(get_read_current_user)]
ApiKeyServiceDep = Annotated[ApiKeyService, Depends(get_api_key_service)]
