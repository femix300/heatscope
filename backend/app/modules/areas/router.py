import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Response
from fastapi.responses import JSONResponse

from app.core.envelope import success_envelope
from app.core.pagination import PaginationParams, get_pagination_params, pagination_meta
from app.modules.areas.dependencies import AreaServiceDep
from app.modules.areas.schemas import AreaCreate, AreaResponse, AreaUpdate
from app.modules.areas.service import AreaResult
from app.modules.auth.dependencies import CurrentUser, SettingsDep

router = APIRouter(prefix="/areas", tags=["areas"])


def _area_body(result: AreaResult) -> dict[str, Any]:
    return AreaResponse(
        id=result.id,
        name=result.name,
        geometry=result.geometry,
        area_km2=result.area_km2,
        created_at=result.created_at,
        updated_at=result.updated_at,
    ).model_dump(by_alias=True, mode="json")


@router.post("", status_code=201, summary="Create an area")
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


@router.get("", summary="List the current user's areas")
async def list_areas(
    service: AreaServiceDep,
    current_user: CurrentUser,
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    sort: Annotated[str, Query()] = "-createdAt",
) -> JSONResponse:
    results, total = await service.list_areas(current_user.id, pagination, sort)
    return JSONResponse(
        content=success_envelope(
            [_area_body(result) for result in results],
            pagination=pagination_meta(pagination, total),
        )
    )


@router.get("/{areaId}", summary="Get an area")
async def get_area(
    area_id: Annotated[uuid.UUID, Path(alias="areaId")],
    service: AreaServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await service.get_area(current_user.id, area_id)
    return JSONResponse(content=success_envelope(_area_body(result)))


@router.patch("/{areaId}", summary="Update an area")
async def update_area(
    area_id: Annotated[uuid.UUID, Path(alias="areaId")],
    payload: AreaUpdate,
    service: AreaServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await service.update_area(current_user.id, area_id, payload.name, payload.geometry)
    return JSONResponse(content=success_envelope(_area_body(result)))


@router.delete("/{areaId}", status_code=204, summary="Delete an area")
async def delete_area(
    area_id: Annotated[uuid.UUID, Path(alias="areaId")],
    service: AreaServiceDep,
    current_user: CurrentUser,
) -> Response:
    await service.delete_area(current_user.id, area_id)
    return Response(status_code=204)
