import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi.responses import JSONResponse, Response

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
from app.core.errors import ErrorDetail, LimitExceededError, ValidationAppError
from app.core.pagination import PaginationParams, get_pagination_params, pagination_meta
from app.modules.analyses.dependencies import AnalysisServiceDep
from app.modules.analyses.export import render_csv_export, render_json_export
from app.modules.analyses.models import AnalysisStatus
from app.modules.analyses.schemas import (
    AnalysisCreate,
    AnalysisExportResponse,
    AnalysisResponse,
    AnalysisResultsResponse,
    AnalysisSort,
)
from app.modules.analyses.service import AnalysisResult, AnalysisResults
from app.modules.api_keys.dependencies import ReadCurrentUser
from app.modules.auth.dependencies import CurrentUser, SettingsDep

router = APIRouter(prefix="/analyses", tags=["analyses"])

_UNAUTHORIZED = (
    "UNAUTHORIZED: access token missing, invalid, or expired, or API key "
    "missing, malformed, expired, or revoked."
)
_READ_AUTH = (
    " Authenticate with a bearer token or a read-only API key in the "
    "X-API-Key header, not both; sending both is a 400. API keys are "
    "accepted only on this and the other analysis read endpoints and the "
    "analysis export, never for writes."
)
# Either credential alone authenticates; FastAPI would otherwise merge the
# two schemes into one AND requirement.
_READ_SECURITY: dict[str, Any] = {"security": [{"BearerAuth": []}, {"ApiKeyAuth": []}]}
_NOT_FOUND = (
    "NOT_FOUND: no such analysis, or it belongs to another user; the two are indistinguishable."
)
_SUBMIT_VALIDATION = (
    "VALIDATION_ERROR for malformed fields, INVALID_DATE_RANGE for an "
    "inverted, over-long, future, pre-1940, or too-recent range (the "
    "message names the latest available end date), or INVALID_GEOMETRY "
    "for an unusable stored area. Details name the field where one applies."
)

AnalysisIdPath = Annotated[
    uuid.UUID,
    Path(
        alias="analysisId",
        description="Analysis ID.",
        examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"],
    ),
]

IdempotencyKeyHeader = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        max_length=255,
        description=(
            "Optional client-generated unique key (a UUID is recommended), "
            "scoped per user. Replaying the same key and payload returns "
            "the original analysis; the same key with a different payload "
            "is a 409 IDEMPOTENCY_CONFLICT."
        ),
        examples=["00000000-0000-4000-8000-000000000001"],
    ),
]


def _analysis_body(result: AnalysisResult) -> dict[str, Any]:
    return AnalysisResponse(
        id=result.id,
        name=result.name,
        area_id=result.area_id,
        status=result.status,
        stage=result.stage,
        data_mode=result.data_mode,
        start_date=result.start_date,
        end_date=result.end_date,
        resolution_meters=result.resolution_meters,
        retry_count=result.retry_count,
        error_code=result.error_code,
        error_message=result.error_message,
        created_at=result.created_at,
        updated_at=result.updated_at,
        started_at=result.started_at,
        completed_at=result.completed_at,
    ).model_dump(by_alias=True, mode="json")


def _results_body(results: AnalysisResults) -> dict[str, Any]:
    contains_synthetic = bool(results.provenance.get("containsSynthetic"))
    return AnalysisResultsResponse(
        analysis_id=results.analysis.id,
        status=results.analysis.status,
        data_mode=results.analysis.data_mode,
        statistics=results.statistics,
        provenance=results.provenance,
        heatmap={
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": cell.geometry,
                    "properties": {
                        "cellIndex": cell.cell_index,
                        "row": cell.row,
                        "column": cell.column,
                        "centerLongitude": cell.center_longitude,
                        "centerLatitude": cell.center_latitude,
                        "meanCelsius": cell.mean_celsius,
                        "minCelsius": cell.min_celsius,
                        "maxCelsius": cell.max_celsius,
                        "heatBand": cell.heat_band,
                        "containsSynthetic": contains_synthetic,
                        "areaKm2": cell.area_km2,
                    },
                }
                for cell in results.cells
            ],
        },
    ).model_dump(by_alias=True, mode="json")


def _clean_idempotency_key(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    if not trimmed or any(ord(character) < 33 or ord(character) == 127 for character in trimmed):
        raise ValidationAppError(
            details=[
                ErrorDetail(
                    field="Idempotency-Key",
                    issue="Must be a non-blank key without spaces or control characters.",
                )
            ]
        )
    return trimmed


@router.post(
    "",
    status_code=202,
    summary="Submit an analysis",
    description=(
        "Validates ownership, date range, resolution, and the bounding-grid "
        "cell count, then queues the analysis and returns 202 with the job "
        "representation immediately. Poll GET /analyses/{analysisId} for "
        "status and stage; fetch results after it succeeds. Submission is "
        "rate limited to 20 per hour per user by default, and at most the "
        "configured number of analyses (3 by default) may be queued or "
        "running per user at once."
    ),
    response_model=Envelope[AnalysisResponse],
    dependencies=[Depends(require_json_content_type)],
    responses={
        202: {
            "model": Envelope[AnalysisResponse],
            "description": "Analysis queued, or the original analysis on an idempotent replay.",
            "headers": {
                "Location": {
                    "schema": {"type": "string"},
                    "description": "URL of the analysis to poll.",
                }
            },
        },
        400: validation_response(_SUBMIT_VALIDATION),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(
            "NOT_FOUND: no such area, or it belongs to another user; the two are indistinguishable."
        ),
        409: error_response(
            "IDEMPOTENCY_CONFLICT: the Idempotency-Key was already used "
            "with a different payload. LIMIT_EXCEEDED: the bounding grid "
            "would exceed the cell cap, or the per-user concurrent "
            "analysis limit is already reached."
        ),
        413: payload_too_large_response(),
        415: unsupported_media_type_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def submit_analysis(
    payload: AnalysisCreate,
    service: AnalysisServiceDep,
    current_user: CurrentUser,
    settings: SettingsDep,
    idempotency_key: IdempotencyKeyHeader = None,
) -> JSONResponse:
    result, _created = await service.submit(
        current_user.id,
        name=payload.name,
        area_id=payload.area_id,
        start_date=payload.start_date,
        end_date=payload.end_date,
        resolution_meters=payload.resolution_meters,
        data_mode=payload.data_mode,
        idempotency_key=_clean_idempotency_key(idempotency_key),
    )
    return JSONResponse(
        status_code=202,
        content=success_envelope(_analysis_body(result)),
        headers={"Location": f"{settings.api_v1_prefix}/analyses/{result.id}"},
    )


@router.get(
    "",
    summary="List the current user's analyses",
    description=(
        "Only the caller's analyses, newest first by default. Filter by "
        "status or areaId; a filter that matches nothing, including an "
        "areaId belonging to another user, is a 200 with an empty data "
        "array and pagination metadata, not a 404. Sort by createdAt, "
        "name, or status, with a leading - for descending; ties break "
        "on id so paging cannot repeat or skip rows." + _READ_AUTH
    ),
    openapi_extra=_READ_SECURITY,
    response_model=Envelope[list[AnalysisResponse]],
    responses={
        200: {
            "model": Envelope[list[AnalysisResponse]],
            "description": "Page of analyses with pagination metadata.",
        },
        400: validation_response(
            "VALIDATION_ERROR: page, limit, sort, status, or areaId outside "
            "the allowed values, or both a bearer token and an API key sent."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def list_analyses(
    service: AnalysisServiceDep,
    current_user: ReadCurrentUser,
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    sort: Annotated[
        AnalysisSort,
        Query(
            description="Sort field; a leading - means descending.",
            examples=["-createdAt"],
        ),
    ] = "-createdAt",
    status: Annotated[
        AnalysisStatus | None,
        Query(
            description="Only analyses in this status.",
            examples=["succeeded"],
        ),
    ] = None,
    area_id: Annotated[
        uuid.UUID | None,
        Query(
            alias="areaId",
            description="Only analyses submitted for this area.",
            examples=["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"],
        ),
    ] = None,
) -> JSONResponse:
    results, total = await service.list_analyses(
        current_user.id, pagination, sort, status=status, area_id=area_id
    )
    return JSONResponse(
        content=success_envelope(
            [_analysis_body(result) for result in results],
            pagination=pagination_meta(pagination, total),
        )
    )


@router.get(
    "/{analysisId}",
    summary="Get an analysis",
    description=(
        "Poll for status and stage. Poll at most every 2 seconds per "
        "analysis and stop on a terminal state (succeeded or failed). A "
        "failed analysis is a successful 200 carrying errorCode and "
        "errorMessage. Another user's analysis returns 404, not 403." + _READ_AUTH
    ),
    openapi_extra=_READ_SECURITY,
    response_model=Envelope[AnalysisResponse],
    responses={
        200: {"model": Envelope[AnalysisResponse], "description": "The analysis."},
        400: validation_response(
            "VALIDATION_ERROR: analysisId is not a valid UUID, or both a "
            "bearer token and an API key were sent."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_NOT_FOUND),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def get_analysis(
    analysis_id: AnalysisIdPath,
    service: AnalysisServiceDep,
    current_user: ReadCurrentUser,
) -> JSONResponse:
    result = await service.get_analysis(current_user.id, analysis_id)
    return JSONResponse(content=success_envelope(_analysis_body(result)))


def _results_etag(results: AnalysisResults) -> str:
    # A succeeded analysis never changes, so id plus completion time is a
    # stable strong validator for exactly this result payload.
    completed = results.analysis.completed_at
    stamp = completed.isoformat() if completed is not None else "unknown"
    return f'"{results.analysis.id}-{stamp}"'


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    if if_none_match is None:
        return False
    candidates = [candidate.strip() for candidate in if_none_match.split(",")]
    return any(candidate == "*" or candidate.removeprefix("W/") == etag for candidate in candidates)


@router.get(
    "/{analysisId}/results",
    summary="Get analysis results",
    description=(
        "Statistics, full provenance, and the GeoJSON heatmap feature "
        "collection. Available only after the analysis succeeds; earlier "
        "requests return 409 INVALID_STATE with the current status. "
        "Synthetic content is labelled in provenance and on every cell. "
        "Results are immutable once succeeded: the response carries an "
        "ETag and Cache-Control: private, and a matching If-None-Match "
        "returns 304. Large responses are gzip-compressed when the "
        "client accepts it." + _READ_AUTH
    ),
    openapi_extra=_READ_SECURITY,
    response_model=Envelope[AnalysisResultsResponse],
    responses={
        200: {
            "model": Envelope[AnalysisResultsResponse],
            "description": "Statistics, provenance, and heatmap.",
            "headers": {
                "ETag": {
                    "schema": {"type": "string"},
                    "description": "Validator for this immutable result; send as If-None-Match.",
                },
                "Cache-Control": {
                    "schema": {"type": "string"},
                    "description": "private: results are per-user data.",
                },
            },
        },
        304: {"description": "If-None-Match matched the current ETag; no body."},
        400: validation_response(
            "VALIDATION_ERROR: analysisId is not a valid UUID, or both a "
            "bearer token and an API key were sent."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_NOT_FOUND),
        409: error_response(
            "INVALID_STATE: the analysis has not succeeded yet; details carry the current status."
        ),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def get_analysis_results(
    request: Request,
    analysis_id: AnalysisIdPath,
    service: AnalysisServiceDep,
    current_user: ReadCurrentUser,
) -> Response:
    results = await service.get_results(current_user.id, analysis_id)
    etag = _results_etag(results)
    headers = {"ETag": etag, "Cache-Control": "private"}
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return JSONResponse(content=success_envelope(_results_body(results)), headers=headers)


@router.get(
    "/{analysisId}/export",
    summary="Export analysis results as CSV or JSON",
    description=(
        "Downloads the succeeded analysis as a file attachment: "
        "format=json (the default) returns the analysis, statistics, "
        "provenance, and cells as one JSON document; format=csv returns "
        "comment rows carrying the analysis name, data mode, synthetic "
        "labelling, and provenance, then one row per cell. The body is "
        "the file itself, not the response envelope. Available only "
        "after the analysis succeeds; earlier requests return 409 "
        "INVALID_STATE. Another user's analysis returns 404, not 403." + _READ_AUTH
    ),
    openapi_extra=_READ_SECURITY,
    responses={
        200: {
            "model": AnalysisExportResponse,
            "description": (
                "The export file as an attachment. JSON matches the "
                "documented schema; CSV is text/csv with the same cells."
            ),
            "content": {
                "text/csv": {"schema": {"type": "string"}},
            },
            "headers": {
                "Content-Disposition": {
                    "schema": {"type": "string"},
                    "description": "Attachment filename, heatscope-analysis-<id>.csv or .json.",
                }
            },
        },
        400: validation_response(
            "VALIDATION_ERROR: analysisId is not a valid UUID, format is "
            "not csv or json, or both a bearer token and an API key were sent."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_NOT_FOUND),
        409: error_response(
            "INVALID_STATE: the analysis has not succeeded yet; details carry "
            "the current status. LIMIT_EXCEEDED: the export exceeds the "
            "configured row cap."
        ),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def export_analysis(
    analysis_id: AnalysisIdPath,
    service: AnalysisServiceDep,
    current_user: ReadCurrentUser,
    settings: SettingsDep,
    export_format: Annotated[
        Literal["csv", "json"],
        Query(
            alias="format",
            description="Export file format: csv or json.",
            examples=["csv"],
        ),
    ] = "json",
) -> Response:
    results = await service.get_results(current_user.id, analysis_id)
    if len(results.cells) > settings.export_max_rows:
        raise LimitExceededError(
            f"This export has {len(results.cells)} cells; "
            f"the limit is {settings.export_max_rows} rows."
        )
    # The filename carries only the UUID, never the user-supplied name, so
    # no name can break or spoof the Content-Disposition header.
    filename = f"heatscope-analysis-{results.analysis.id}.{export_format}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    if export_format == "csv":
        return Response(
            content=render_csv_export(results),
            media_type="text/csv",
            headers=headers,
        )
    return JSONResponse(
        content=render_json_export(results, _analysis_body(results.analysis)),
        headers=headers,
    )
