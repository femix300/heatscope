import uuid
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from app.core.schemas import CamelModel, RequestModel, UtcDatetime
from app.integrations.weather.provider import DataMode
from app.modules.analyses.schemas import AnalysisProvenance
from app.modules.monitoring.models import ComparisonOperator, MonitoringMetric

MonitoringRuleSort = Literal["createdAt", "-createdAt", "name", "-name"]
AlertSort = Literal["createdAt", "-createdAt"]

_RULE_EXAMPLE = "Ikeja heat watch"
_AREA_EXAMPLE = "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"


class SuppressedReason(StrEnum):
    NONE = "none"
    DUPLICATE_WINDOW = "duplicate_window"
    COOLDOWN = "cooldown"
    CONDITION_NOT_MET = "condition_not_met"


def _clean_name(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("name must not be blank")
    if len(trimmed) > 120:
        raise ValueError("name must be at most 120 characters after trimming")
    if any(ord(character) < 32 or ord(character) == 127 for character in trimmed):
        raise ValueError("name must not contain control characters")
    return trimmed


def _reject_non_number(value: object) -> object:
    # JSON numbers arrive as int or float; a string threshold is a client bug
    # to surface, not a value to coerce silently.
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("must be a number")
    return float(value)


ThresholdCelsius = Annotated[
    float,
    Field(
        ge=-20,
        le=60,
        allow_inf_nan=False,
        description="Threshold in degrees Celsius, between -20 and 60.",
        examples=[33.0],
    ),
]


class MonitoringRuleCreate(RequestModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": _RULE_EXAMPLE,
                    "areaId": _AREA_EXAMPLE,
                    "metric": "mean_temperature",
                    "operator": "gt",
                    "thresholdCelsius": 33.0,
                    "windowDays": 7,
                    "dataMode": "hybrid",
                    "resolutionMeters": 500,
                    "cooldownMinutes": 360,
                    "isActive": True,
                }
            ]
        }
    )

    name: Annotated[
        str,
        Field(
            min_length=1,
            max_length=120,
            description="Trimmed; must not be blank or contain control characters.",
            examples=[_RULE_EXAMPLE],
        ),
    ]
    area_id: Annotated[
        uuid.UUID,
        Field(
            description="An area owned by the caller; another user's area returns 404.",
            examples=[_AREA_EXAMPLE],
        ),
    ]
    metric: Annotated[
        MonitoringMetric,
        Field(
            default=MonitoringMetric.MEAN_TEMPERATURE,
            description=(
                "mean_temperature is the area-weighted mean of cell means; "
                "max_temperature the maximum cell maximum; min_temperature "
                "the minimum cell minimum."
            ),
        ),
    ]
    operator: Annotated[
        ComparisonOperator,
        Field(default=ComparisonOperator.GT, description="Comparison against the threshold."),
    ]
    threshold_celsius: ThresholdCelsius
    window_days: Annotated[
        StrictInt,
        Field(
            default=7,
            ge=1,
            le=31,
            description="Evaluation window length in days, ending at the latest available date.",
            examples=[7],
        ),
    ]
    data_mode: Annotated[
        DataMode,
        Field(
            default=DataMode.HYBRID,
            description=(
                "real is archive data only, synthetic is generated and labelled, "
                "hybrid is the real baseline plus labelled synthetic variation. "
                "Real and hybrid windows end outside the archive lag; synthetic "
                "windows end today (UTC)."
            ),
            examples=["hybrid"],
        ),
    ]
    resolution_meters: Annotated[
        StrictInt,
        Field(
            default=500,
            ge=100,
            le=1000,
            description="Grid cell size in metres. A whole number.",
            examples=[500],
        ),
    ]
    cooldown_minutes: Annotated[
        StrictInt | None,
        Field(
            default=None,
            ge=0,
            le=10080,
            description=(
                "Minimum minutes before a continuing breach can alert again. "
                "Omitted uses the configured default (360 unless changed)."
            ),
            examples=[360],
        ),
    ]
    is_active: Annotated[
        StrictBool,
        Field(default=True, description="Inactive rules are not evaluated on schedule."),
    ]

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        # Trim before the length check so surrounding whitespace cannot
        # reject a name that fits once stored.
        return _clean_name(value) if isinstance(value, str) else value

    @field_validator("threshold_celsius", mode="before")
    @classmethod
    def threshold_is_number(cls, value: object) -> object:
        return _reject_non_number(value)

    @model_validator(mode="after")
    def reject_explicit_null_cooldown(self) -> "MonitoringRuleCreate":
        # Omitted means the configured default; explicit null is a client
        # bug, rejected exactly as on update.
        if "cooldown_minutes" in self.model_fields_set and self.cooldown_minutes is None:
            raise ValueError("cooldown_minutes must not be null")
        return self


class MonitoringRuleUpdate(RequestModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"thresholdCelsius": 34.0, "isActive": False}]}
    )

    name: (
        Annotated[
            str,
            Field(
                min_length=1,
                max_length=120,
                description="Trimmed; must not be blank or contain control characters.",
                examples=[_RULE_EXAMPLE],
            ),
        ]
        | None
    ) = None
    area_id: Annotated[uuid.UUID | None, Field(examples=[_AREA_EXAMPLE])] = None
    metric: MonitoringMetric | None = None
    operator: ComparisonOperator | None = None
    threshold_celsius: ThresholdCelsius | None = None
    window_days: Annotated[StrictInt | None, Field(ge=1, le=31, examples=[7])] = None
    data_mode: DataMode | None = None
    resolution_meters: Annotated[StrictInt | None, Field(ge=100, le=1000, examples=[500])] = None
    cooldown_minutes: Annotated[StrictInt | None, Field(ge=0, le=10080, examples=[360])] = None
    is_active: StrictBool | None = None

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        if value is None:
            return None
        return _clean_name(value) if isinstance(value, str) else value

    @field_validator("threshold_celsius", mode="before")
    @classmethod
    def threshold_is_number(cls, value: object) -> object:
        if value is None:
            return value
        return _reject_non_number(value)

    @model_validator(mode="after")
    def reject_explicit_nulls_and_empty_patch(self) -> "MonitoringRuleUpdate":
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} must not be null")
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update.")
        return self


class MonitoringRuleResponse(CamelModel):
    id: Annotated[uuid.UUID, Field(examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"])]
    name: Annotated[str, Field(examples=[_RULE_EXAMPLE])]
    area_id: Annotated[uuid.UUID, Field(examples=[_AREA_EXAMPLE])]
    area_name: Annotated[str, Field(examples=["Ikeja study area"])]
    metric: MonitoringMetric
    operator: ComparisonOperator
    threshold_celsius: Annotated[float, Field(examples=[33.0])]
    window_days: int
    data_mode: DataMode
    resolution_meters: int
    cooldown_minutes: int
    is_active: bool
    last_evaluated_at: UtcDatetime | None
    last_observed_value_celsius: float | None
    last_window_start: date | None
    last_window_end: date | None
    last_condition_met: bool | None
    last_alert_at: UtcDatetime | None
    created_at: Annotated[UtcDatetime, Field(examples=["2026-12-31T04:30:00Z"])]
    updated_at: Annotated[UtcDatetime, Field(examples=["2026-12-31T04:30:00Z"])]


class MonitoringRuleDeleteResponse(CamelModel):
    message: Annotated[
        str,
        Field(
            description="Confirmation the rule and its alerts were deleted.",
            examples=["Monitoring rule deleted successfully."],
        ),
    ]


class EvaluationResponse(CamelModel):
    window_start: date
    window_end: date
    observed_value_celsius: float
    condition_met: bool
    alert_created: bool
    suppressed_reason: SuppressedReason
    alert_id: uuid.UUID | None
    provenance: AnalysisProvenance


class MonitoringEvaluationResponse(CamelModel):
    rule: MonitoringRuleResponse
    evaluation: EvaluationResponse


class AlertResponse(CamelModel):
    id: Annotated[uuid.UUID, Field(examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"])]
    rule_id: uuid.UUID
    rule_name: Annotated[str, Field(examples=[_RULE_EXAMPLE])]
    area_id: uuid.UUID
    area_name: Annotated[str, Field(examples=["Ikeja study area"])]
    metric: MonitoringMetric
    operator: ComparisonOperator
    threshold_celsius: float
    observed_value_celsius: float
    window_start: date
    window_end: date
    data_mode: DataMode
    resolution_meters: Annotated[
        int, Field(description="Grid cell size the alert was evaluated at, in metres.")
    ]
    contains_synthetic: Annotated[
        bool,
        Field(description="True when any part of the observed value is generated, never hidden."),
    ]
    provenance: AnalysisProvenance
    message: str
    is_read: bool
    read_at: UtcDatetime | None
    created_at: Annotated[UtcDatetime, Field(examples=["2026-12-31T04:30:00Z"])]


class UnreadCountResponse(CamelModel):
    unread_count: Annotated[int, Field(description="The caller's unread alerts.", examples=[2])]


class MarkAllReadResponse(CamelModel):
    message: Annotated[str, Field(examples=["Alerts marked as read."])]
    updated_count: Annotated[
        int, Field(description="Alerts changed by this call; already-read ones do not count.")
    ]
