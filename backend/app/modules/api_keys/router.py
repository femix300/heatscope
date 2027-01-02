import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path
from fastapi.responses import JSONResponse

from app.core.dependencies import require_empty_body, require_json_content_type
from app.core.envelope import (
    Envelope,
    error_response,
    internal_error_response,
    payload_too_large_response,
    rate_limited_response,
    success_envelope,
    unauthorized_response,
    unsupported_media_type_response,
    validation_response,
)
from app.modules.api_keys.dependencies import ApiKeyServiceDep
from app.modules.api_keys.schemas import (
    ApiKeyCreate,
    ApiKeyCreatedResponse,
    ApiKeyDeleteResponse,
    ApiKeyResponse,
)
from app.modules.api_keys.service import ApiKeyResult
from app.modules.auth.dependencies import CurrentUser

router = APIRouter(prefix="/api-keys", tags=["api-keys"])

_UNAUTHORIZED = (
    "UNAUTHORIZED: access token missing, invalid, or expired. "
    "API keys cannot manage API keys; a bearer token is required."
)
_NOT_FOUND = (
    "NOT_FOUND: no such API key, or it belongs to another user; the two are indistinguishable."
)

KeyIdPath = Annotated[
    uuid.UUID,
    Path(
        alias="keyId",
        description="API key ID.",
        examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"],
    ),
]


def _key_body(result: ApiKeyResult) -> dict[str, Any]:
    return ApiKeyResponse(
        id=result.id,
        name=result.name,
        prefix=result.prefix,
        expires_at=result.expires_at,
        last_used_at=result.last_used_at,
        revoked_at=result.revoked_at,
        created_at=result.created_at,
        is_active=result.is_active,
    ).model_dump(by_alias=True, mode="json")


@router.post(
    "",
    status_code=201,
    summary="Create an API key",
    description=(
        "Creates a read-only API key owned by the caller. The raw key is "
        "returned exactly once in this response and only its SHA-256 hash "
        "is stored, so copy it now; it cannot be shown again. Send it as "
        "the X-API-Key header on the analysis read endpoints and the "
        "analysis export. At most the configured number of active keys "
        "per user (10 by default); expired and revoked keys do not count. "
        "A bearer token is required: an API key cannot create keys."
    ),
    response_model=Envelope[ApiKeyCreatedResponse],
    dependencies=[Depends(require_json_content_type)],
    responses={
        201: {
            "model": Envelope[ApiKeyCreatedResponse],
            "description": "API key created; the raw key appears only here.",
        },
        400: validation_response(
            "VALIDATION_ERROR: name blank, over 120 characters, or holding "
            "control characters, or expiresInDays outside 1 to 365."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        409: error_response("LIMIT_EXCEEDED: the caller already has the maximum active API keys."),
        413: payload_too_large_response(),
        415: unsupported_media_type_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def create_api_key(
    payload: ApiKeyCreate,
    service: ApiKeyServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    created = await service.create_key(
        current_user.id,
        name=payload.name,
        expires_in_days=payload.expires_in_days,
    )
    body = ApiKeyCreatedResponse(
        id=created.key.id,
        name=created.key.name,
        prefix=created.key.prefix,
        api_key=created.raw_key,
        expires_at=created.key.expires_at,
        created_at=created.key.created_at,
    ).model_dump(by_alias=True, mode="json")
    return JSONResponse(status_code=201, content=success_envelope(body))


@router.get(
    "",
    summary="List the current user's API keys",
    description=(
        "Only the caller's keys, newest first, including revoked and "
        "expired ones so their state stays visible. The raw key and its "
        "hash never appear; prefix identifies a key. A bearer token is "
        "required: an API key cannot list keys."
    ),
    response_model=Envelope[list[ApiKeyResponse]],
    responses={
        200: {
            "model": Envelope[list[ApiKeyResponse]],
            "description": "The caller's API keys.",
        },
        401: unauthorized_response(_UNAUTHORIZED),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def list_api_keys(
    service: ApiKeyServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    results = await service.list_keys(current_user.id)
    return JSONResponse(content=success_envelope([_key_body(result) for result in results]))


@router.delete(
    "/{keyId}",
    summary="Revoke an API key",
    description=(
        "Revokes the caller's key with immediate effect on the next "
        "request. Revoking an already-revoked key returns the same 200, "
        "so a retry after a lost response is safe. Another user's key "
        "returns 404, not 403. No request body. A bearer token is "
        "required: an API key cannot revoke keys."
    ),
    response_model=Envelope[ApiKeyDeleteResponse],
    dependencies=[Depends(require_empty_body)],
    responses={
        200: {
            "model": Envelope[ApiKeyDeleteResponse],
            "description": "API key revoked, or already revoked.",
        },
        400: validation_response(
            "VALIDATION_ERROR: keyId is not a valid UUID, or a body was sent."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_NOT_FOUND),
        413: payload_too_large_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def revoke_api_key(
    key_id: KeyIdPath,
    service: ApiKeyServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    await service.revoke_key(current_user.id, key_id)
    return JSONResponse(
        content=success_envelope(
            ApiKeyDeleteResponse(message="API key revoked successfully.").model_dump(by_alias=True)
        )
    )
