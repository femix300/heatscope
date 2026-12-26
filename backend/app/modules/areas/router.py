import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import JSONResponse

from app.core.dependencies import require_json_content_type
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
from app.core.pagination import PaginationParams, get_pagination_params, pagination_meta
from app.modules.areas.dependencies import AreaServiceDep
from app.modules.areas.schemas import (
    AreaCreate,
    AreaDeleteResponse,
    AreaResponse,
    AreaSort,
    AreaUpdate,
)
from app.modules.areas.service import AreaResult
from app.modules.auth.dependencies import CurrentUser, SettingsDep

router = APIRouter(prefix="/areas", tags=["areas"])

_UNAUTHORIZED = "UNAUTHORIZED: access token missing, invalid, or expired."
_NOT_FOUND = (
    "NOT_FOUND: no such area, or it belongs to another user; the two are indistinguishable."
)
_GEOMETRY_VALIDATION = (
    "VALIDATION_ERROR for malformed fields, or INVALID_GEOMETRY when the "
    "GeoJSON parses but the polygon is unusable: wrong type, extra members "
    "(including crs), self-intersecting, empty, zero-area, out-of-range "
    "coordinates, an antimeridian-crossing edge, or over the vertex or "
    "area limits. Details name the field."
)

AreaIdPath = Annotated[
    uuid.UUID,
    Path(
        alias="areaId",
        description="Area ID.",
        examples=["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"],
    ),
]


def _area_body(result: AreaResult) -> dict[str, Any]:
    return AreaResponse(
        id=result.id,
        name=result.name,
        geometry=result.geometry,
        area_km2=result.area_km2,
        created_at=result.created_at,
        updated_at=result.updated_at,
    ).model_dump(by_alias=True, mode="json")


@router.post(
    "",
    status_code=201,
    summary="Create an area",
    description=(
        "Creates an area owned by the caller. Geometry is a GeoJSON Polygon, "
        "longitude first, with only type and coordinates members; by default "
        "at most 1,000 vertices in total and 2,500 km2."
    ),
    response_model=Envelope[AreaResponse],
    dependencies=[Depends(require_json_content_type)],
    responses={
        201: {
            "model": Envelope[AreaResponse],
            "description": "Area created.",
            "headers": {
                "Location": {
                    "schema": {"type": "string"},
                    "description": "URL of the created area.",
                }
            },
        },
        400: validation_response(_GEOMETRY_VALIDATION),
        401: unauthorized_response(_UNAUTHORIZED),
        413: payload_too_large_response(),
        415: unsupported_media_type_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def create_area(
    payload: AreaCreate,
    service: AreaServiceDep,
    current_user: CurrentUser,
    settings: SettingsDep,
) -> JSONResponse:
    result = await service.create_area(current_user.id, payload.name, payload.geometry)
    return JSONResponse(
        status_code=201,
        content=success_envelope(_area_body(result)),
        headers={"Location": f"{settings.api_v1_prefix}/areas/{result.id}"},
    )


@router.get(
    "",
    summary="List the current user's areas",
    description=(
        "Only the caller's areas. An empty result is a 200 with an empty "
        "data array and pagination metadata."
    ),
    response_model=Envelope[list[AreaResponse]],
    responses={
        200: {
            "model": Envelope[list[AreaResponse]],
            "description": "Page of areas with pagination metadata.",
        },
        400: validation_response(
            "VALIDATION_ERROR: page, limit, or sort outside the allowed values."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def list_areas(
    service: AreaServiceDep,
    current_user: CurrentUser,
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    sort: Annotated[
        AreaSort,
        Query(
            description="Sort field; a leading - means descending.",
            examples=["-createdAt"],
        ),
    ] = "-createdAt",
) -> JSONResponse:
    results, total = await service.list_areas(current_user.id, pagination, sort)
    return JSONResponse(
        content=success_envelope(
            [_area_body(result) for result in results],
            pagination=pagination_meta(pagination, total),
        )
    )


@router.get(
    "/{areaId}",
    summary="Get an area",
    description="Another user's area returns 404, not 403.",
    response_model=Envelope[AreaResponse],
    responses={
        200: {"model": Envelope[AreaResponse], "description": "The area."},
        400: validation_response("VALIDATION_ERROR: areaId is not a valid UUID."),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_NOT_FOUND),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def get_area(
    area_id: AreaIdPath,
    service: AreaServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await service.get_area(current_user.id, area_id)
    return JSONResponse(content=success_envelope(_area_body(result)))


@router.patch(
    "/{areaId}",
    summary="Update an area",
    description=(
        "Only supplied fields change. At least one field is required and an "
        "explicit null is rejected rather than treated as clearing the field."
    ),
    response_model=Envelope[AreaResponse],
    dependencies=[Depends(require_json_content_type)],
    responses={
        200: {"model": Envelope[AreaResponse], "description": "The updated area."},
        400: validation_response(_GEOMETRY_VALIDATION),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_NOT_FOUND),
        413: payload_too_large_response(),
        415: unsupported_media_type_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def update_area(
    area_id: AreaIdPath,
    payload: AreaUpdate,
    service: AreaServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await service.update_area(current_user.id, area_id, payload.name, payload.geometry)
    return JSONResponse(content=success_envelope(_area_body(result)))


@router.delete(
    "/{areaId}",
    summary="Delete an area",
    description=(
        "Deletes the area and returns a confirmation message. Deleting an "
        "already-deleted area returns 404."
    ),
    response_model=Envelope[AreaDeleteResponse],
    responses={
        200: {
            "model": Envelope[AreaDeleteResponse],
            "description": "Area deleted; confirmation message returned.",
        },
        400: validation_response("VALIDATION_ERROR: areaId is not a valid UUID."),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_NOT_FOUND),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def delete_area(
    area_id: AreaIdPath,
    service: AreaServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    await service.delete_area(current_user.id, area_id)
    return JSONResponse(
        content=success_envelope(
            AreaDeleteResponse(message="Area deleted successfully.").model_dump(by_alias=True)
        )
    )
