import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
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
from app.core.pagination import PaginationParams, get_pagination_params, pagination_meta
from app.modules.auth.dependencies import CurrentUser, SettingsDep
from app.modules.monitoring.dependencies import MonitoringServiceDep
from app.modules.monitoring.schemas import (
    AlertResponse,
    AlertSort,
    EvaluationResponse,
    MarkAllReadResponse,
    MonitoringEvaluationResponse,
    MonitoringRuleCreate,
    MonitoringRuleDeleteResponse,
    MonitoringRuleResponse,
    MonitoringRuleSort,
    MonitoringRuleUpdate,
    UnreadCountResponse,
)
from app.modules.monitoring.service import (
    AlertResult,
    EvaluationResult,
    MonitoringRuleChanges,
    MonitoringRuleResult,
)

rules_router = APIRouter(prefix="/monitoring-rules", tags=["monitoring"])
alerts_router = APIRouter(prefix="/alerts", tags=["monitoring"])

_UNAUTHORIZED = "UNAUTHORIZED: access token missing, invalid, or expired."
_RULE_NOT_FOUND = (
    "NOT_FOUND: no such monitoring rule, or it belongs to another user; "
    "the two are indistinguishable."
)
_AREA_NOT_FOUND = (
    "NOT_FOUND: no such area, or it belongs to another user; the two are indistinguishable."
)
_ALERT_NOT_FOUND = (
    "NOT_FOUND: no such alert, or it belongs to another user; the two are indistinguishable."
)

RuleIdPath = Annotated[
    uuid.UUID,
    Path(
        alias="ruleId",
        description="Monitoring rule ID.",
        examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"],
    ),
]
AlertIdPath = Annotated[
    uuid.UUID,
    Path(
        alias="alertId",
        description="Alert ID.",
        examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"],
    ),
]


def _rule_body(result: MonitoringRuleResult) -> dict[str, Any]:
    return MonitoringRuleResponse(
        id=result.id,
        name=result.name,
        area_id=result.area_id,
        area_name=result.area_name,
        metric=result.metric,
        operator=result.operator,
        threshold_celsius=result.threshold_celsius,
        window_days=result.window_days,
        data_mode=result.data_mode,
        resolution_meters=result.resolution_meters,
        cooldown_minutes=result.cooldown_minutes,
        is_active=result.is_active,
        last_evaluated_at=result.last_evaluated_at,
        last_observed_value_celsius=result.last_observed_value_celsius,
        last_window_start=result.last_window_start,
        last_window_end=result.last_window_end,
        last_condition_met=result.last_condition_met,
        last_alert_at=result.last_alert_at,
        created_at=result.created_at,
        updated_at=result.updated_at,
    ).model_dump(by_alias=True, mode="json")


def _evaluation_body(result: EvaluationResult) -> dict[str, Any]:
    return MonitoringEvaluationResponse(
        rule=MonitoringRuleResponse(**_rule_body(result.rule)),
        evaluation=EvaluationResponse(
            window_start=result.window_start,
            window_end=result.window_end,
            observed_value_celsius=result.observed_value_celsius,
            condition_met=result.condition_met,
            alert_created=result.alert_created,
            suppressed_reason=result.suppressed_reason,
            alert_id=result.alert_id,
            provenance=result.provenance,
        ),
    ).model_dump(by_alias=True, mode="json")


def _alert_body(result: AlertResult) -> dict[str, Any]:
    return AlertResponse(
        id=result.id,
        rule_id=result.rule_id,
        rule_name=result.rule_name,
        area_id=result.area_id,
        area_name=result.area_name,
        metric=result.metric,
        operator=result.operator,
        threshold_celsius=result.threshold_celsius,
        observed_value_celsius=result.observed_value_celsius,
        window_start=result.window_start,
        window_end=result.window_end,
        data_mode=result.data_mode,
        resolution_meters=result.resolution_meters,
        contains_synthetic=result.contains_synthetic,
        provenance=result.provenance,
        message=result.message,
        is_read=result.is_read,
        read_at=result.read_at,
        created_at=result.created_at,
    ).model_dump(by_alias=True, mode="json")


@rules_router.post(
    "",
    status_code=201,
    summary="Create a monitoring rule",
    description=(
        "Creates a rule owned by the caller for an area the caller owns. "
        "Defaults: mean_temperature, gt, 7-day window, hybrid data, 500 m "
        "resolution, the configured cooldown (360 minutes), active. The "
        "area/resolution pair must grid within the cell cap, checked here. "
        "At most 20 active rules per user (config may lower it)."
    ),
    response_model=Envelope[MonitoringRuleResponse],
    dependencies=[Depends(require_json_content_type)],
    responses={
        201: {
            "model": Envelope[MonitoringRuleResponse],
            "description": "Monitoring rule created.",
            "headers": {
                "Location": {
                    "schema": {"type": "string"},
                    "description": "URL of the created rule.",
                }
            },
        },
        400: validation_response(),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_AREA_NOT_FOUND),
        409: error_response(
            "LIMIT_EXCEEDED: the caller already has the maximum active monitoring rules."
        ),
        413: payload_too_large_response(),
        415: unsupported_media_type_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def create_monitoring_rule(
    payload: MonitoringRuleCreate,
    service: MonitoringServiceDep,
    current_user: CurrentUser,
    settings: SettingsDep,
) -> JSONResponse:
    result = await service.create_rule(
        current_user.id,
        name=payload.name,
        area_id=payload.area_id,
        metric=payload.metric,
        operator=payload.operator,
        threshold_celsius=payload.threshold_celsius,
        window_days=payload.window_days,
        data_mode=payload.data_mode,
        resolution_meters=payload.resolution_meters,
        cooldown_minutes=payload.cooldown_minutes,
        is_active=payload.is_active,
    )
    return JSONResponse(
        status_code=201,
        content=success_envelope(_rule_body(result)),
        headers={"Location": f"{settings.api_v1_prefix}/monitoring-rules/{result.id}"},
    )


@rules_router.get(
    "",
    summary="List the current user's monitoring rules",
    description=(
        "Only the caller's rules, newest first by default. Filter by "
        "isActive or areaId; a filter that matches nothing, including an "
        "areaId belonging to another user, is a 200 with an empty data array."
    ),
    response_model=Envelope[list[MonitoringRuleResponse]],
    responses={
        200: {
            "model": Envelope[list[MonitoringRuleResponse]],
            "description": "Page of monitoring rules with pagination metadata.",
        },
        400: validation_response(
            "VALIDATION_ERROR: page, limit, sort, isActive, or areaId outside the allowed values."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def list_monitoring_rules(
    service: MonitoringServiceDep,
    current_user: CurrentUser,
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    sort: Annotated[
        MonitoringRuleSort,
        Query(description="Sort field; a leading - means descending.", examples=["-createdAt"]),
    ] = "-createdAt",
    is_active: Annotated[
        bool | None,
        Query(alias="isActive", description="Only active or only inactive rules."),
    ] = None,
    area_id: Annotated[
        uuid.UUID | None,
        Query(alias="areaId", description="Only rules for this area."),
    ] = None,
) -> JSONResponse:
    results, total = await service.list_rules(
        current_user.id, pagination, sort, is_active=is_active, area_id=area_id
    )
    return JSONResponse(
        content=success_envelope(
            [_rule_body(result) for result in results],
            pagination=pagination_meta(pagination, total),
        )
    )


@rules_router.get(
    "/{ruleId}",
    summary="Get a monitoring rule",
    description="Another user's rule returns 404, not 403.",
    response_model=Envelope[MonitoringRuleResponse],
    responses={
        200: {"model": Envelope[MonitoringRuleResponse], "description": "The monitoring rule."},
        400: validation_response("VALIDATION_ERROR: ruleId is not a valid UUID."),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_RULE_NOT_FOUND),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def get_monitoring_rule(
    rule_id: RuleIdPath,
    service: MonitoringServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await service.get_rule(current_user.id, rule_id)
    return JSONResponse(content=success_envelope(_rule_body(result)))


@rules_router.patch(
    "/{ruleId}",
    summary="Update a monitoring rule",
    description=(
        "Only supplied fields change; at least one is required and explicit "
        "nulls are rejected. Changing the area, metric, operator, threshold, "
        "window, data mode, or resolution clears the last-evaluation fields "
        "because they measured a different condition. Changing the area or "
        "resolution re-checks grid feasibility; activating counts against "
        "the active-rule cap."
    ),
    response_model=Envelope[MonitoringRuleResponse],
    dependencies=[Depends(require_json_content_type)],
    responses={
        200: {
            "model": Envelope[MonitoringRuleResponse],
            "description": "The updated monitoring rule.",
        },
        400: validation_response(),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(f"{_RULE_NOT_FOUND} {_AREA_NOT_FOUND}"),
        409: error_response(
            "LIMIT_EXCEEDED: activating would exceed the maximum active monitoring rules."
        ),
        413: payload_too_large_response(),
        415: unsupported_media_type_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def update_monitoring_rule(
    rule_id: RuleIdPath,
    payload: MonitoringRuleUpdate,
    service: MonitoringServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await service.update_rule(
        current_user.id,
        rule_id,
        MonitoringRuleChanges(
            fields_set=frozenset(payload.model_fields_set),
            name=payload.name,
            area_id=payload.area_id,
            metric=payload.metric,
            operator=payload.operator,
            threshold_celsius=payload.threshold_celsius,
            window_days=payload.window_days,
            data_mode=payload.data_mode,
            resolution_meters=payload.resolution_meters,
            cooldown_minutes=payload.cooldown_minutes,
            is_active=payload.is_active,
        ),
    )
    return JSONResponse(content=success_envelope(_rule_body(result)))


@rules_router.delete(
    "/{ruleId}",
    summary="Delete a monitoring rule",
    description=(
        "Deletes the rule and its alerts, returning a confirmation message. "
        "Deleting an already-deleted rule returns 404. No request body."
    ),
    response_model=Envelope[MonitoringRuleDeleteResponse],
    dependencies=[Depends(require_empty_body)],
    responses={
        200: {
            "model": Envelope[MonitoringRuleDeleteResponse],
            "description": "Monitoring rule deleted; confirmation message returned.",
        },
        400: validation_response(
            "VALIDATION_ERROR: ruleId is not a valid UUID, or a body was sent."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_RULE_NOT_FOUND),
        413: payload_too_large_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def delete_monitoring_rule(
    rule_id: RuleIdPath,
    service: MonitoringServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    await service.delete_rule(current_user.id, rule_id)
    return JSONResponse(
        content=success_envelope(
            MonitoringRuleDeleteResponse(
                message="Monitoring rule deleted successfully."
            ).model_dump(by_alias=True)
        )
    )


@rules_router.post(
    "/{ruleId}/evaluate",
    summary="Evaluate a monitoring rule now",
    description=(
        "Evaluates the rule's latest window immediately: real and hybrid "
        "windows end outside the archive lag, synthetic windows end today "
        "(UTC). A breach creates one alert per window and condition; repeat "
        "evaluations report suppressedReason duplicate_window, and a "
        "continuing breach inside the cooldown reports cooldown. Manual "
        "evaluation is rate limited per user like analysis submission, and "
        "the limit counts before validation. Inactive rules return 409 "
        "INVALID_STATE. No request body."
    ),
    response_model=Envelope[MonitoringEvaluationResponse],
    dependencies=[Depends(require_empty_body)],
    responses={
        200: {
            "model": Envelope[MonitoringEvaluationResponse],
            "description": "The rule after evaluation, with the evaluation outcome.",
        },
        400: validation_response(
            "VALIDATION_ERROR: ruleId is not a valid UUID, a body was sent, or "
            "the stored area geometry is unusable (INVALID_GEOMETRY)."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_RULE_NOT_FOUND),
        409: error_response(
            "INVALID_STATE: the rule is inactive, or it changed during evaluation. "
            "LIMIT_EXCEEDED: the grid would exceed the cell cap."
        ),
        413: payload_too_large_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
        503: error_response(
            "PROVIDER_UNAVAILABLE: weather data could not be fetched; hybrid "
            "mode never falls back silently to synthetic data."
        ),
    },
)
async def evaluate_monitoring_rule(
    rule_id: RuleIdPath,
    service: MonitoringServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await service.evaluate_rule(current_user.id, rule_id)
    return JSONResponse(content=success_envelope(_evaluation_body(result)))


@alerts_router.get(
    "",
    summary="List the current user's alerts",
    description=(
        "Only the caller's alerts, newest first by default. Filter by read "
        "or ruleId; a filter that matches nothing, including a ruleId "
        "belonging to another user, is a 200 with an empty data array."
    ),
    response_model=Envelope[list[AlertResponse]],
    responses={
        200: {
            "model": Envelope[list[AlertResponse]],
            "description": "Page of alerts with pagination metadata.",
        },
        400: validation_response(
            "VALIDATION_ERROR: page, limit, sort, read, or ruleId outside the allowed values."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def list_alerts(
    service: MonitoringServiceDep,
    current_user: CurrentUser,
    pagination: Annotated[PaginationParams, Depends(get_pagination_params)],
    sort: Annotated[
        AlertSort,
        Query(description="Sort field; a leading - means descending.", examples=["-createdAt"]),
    ] = "-createdAt",
    read: Annotated[
        bool | None,
        Query(description="true for read alerts only, false for unread only."),
    ] = None,
    rule_id: Annotated[
        uuid.UUID | None,
        Query(alias="ruleId", description="Only alerts raised by this rule."),
    ] = None,
) -> JSONResponse:
    results, total = await service.list_alerts(
        current_user.id, pagination, sort, is_read=read, rule_id=rule_id
    )
    return JSONResponse(
        content=success_envelope(
            [_alert_body(result) for result in results],
            pagination=pagination_meta(pagination, total),
        )
    )


@alerts_router.get(
    "/unread-count",
    summary="Count the current user's unread alerts",
    response_model=Envelope[UnreadCountResponse],
    responses={
        200: {"model": Envelope[UnreadCountResponse], "description": "Unread alert count."},
        401: unauthorized_response(_UNAUTHORIZED),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def get_unread_count(
    service: MonitoringServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    count = await service.unread_count(current_user.id)
    return JSONResponse(
        content=success_envelope(UnreadCountResponse(unread_count=count).model_dump(by_alias=True))
    )


@alerts_router.patch(
    "/{alertId}/read",
    summary="Mark an alert as read",
    description=(
        "Idempotent: marking an already-read alert returns it unchanged. No request body."
    ),
    response_model=Envelope[AlertResponse],
    dependencies=[Depends(require_empty_body)],
    responses={
        200: {"model": Envelope[AlertResponse], "description": "The alert, now read."},
        400: validation_response(
            "VALIDATION_ERROR: alertId is not a valid UUID, or a body was sent."
        ),
        401: unauthorized_response(_UNAUTHORIZED),
        404: error_response(_ALERT_NOT_FOUND),
        413: payload_too_large_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def mark_alert_read(
    alert_id: AlertIdPath,
    service: MonitoringServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await service.mark_alert_read(current_user.id, alert_id)
    return JSONResponse(content=success_envelope(_alert_body(result)))


@alerts_router.post(
    "/mark-all-read",
    summary="Mark all the current user's alerts as read",
    description=(
        "Only the caller's unread alerts change; updatedCount says how many. No request body."
    ),
    response_model=Envelope[MarkAllReadResponse],
    dependencies=[Depends(require_empty_body)],
    responses={
        200: {"model": Envelope[MarkAllReadResponse], "description": "Alerts marked as read."},
        400: validation_response("VALIDATION_ERROR: a body was sent."),
        401: unauthorized_response(_UNAUTHORIZED),
        413: payload_too_large_response(),
        429: rate_limited_response(),
        500: internal_error_response(),
    },
)
async def mark_all_alerts_read(
    service: MonitoringServiceDep,
    current_user: CurrentUser,
) -> JSONResponse:
    updated = await service.mark_all_alerts_read(current_user.id)
    return JSONResponse(
        content=success_envelope(
            MarkAllReadResponse(message="Alerts marked as read.", updated_count=updated).model_dump(
                by_alias=True
            )
        )
    )
