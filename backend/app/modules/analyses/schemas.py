import uuid
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, field_validator

from app.core.schemas import CamelModel, RequestModel, UtcDatetime
from app.geospatial.classification import HeatBand
from app.integrations.weather.provider import DataMode
from app.modules.analyses.models import AnalysisStage, AnalysisStatus

_NAME_EXAMPLE = "Ikeja heat check, December 2026"


def _clean_name(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("name must not be blank")
    if any(ord(character) < 32 or ord(character) == 127 for character in trimmed):
        raise ValueError("name must not contain control characters")
    return trimmed


class AnalysisCreate(RequestModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "name": _NAME_EXAMPLE,
                    "areaId": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
                    "startDate": "2026-12-01",
                    "endDate": "2026-12-07",
                    "resolutionMeters": 500,
                    "dataMode": "hybrid",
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
            examples=[_NAME_EXAMPLE],
        ),
    ]
    area_id: Annotated[
        uuid.UUID,
        Field(
            description="An area owned by the caller; another user's area returns 404.",
            examples=["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"],
        ),
    ]
    start_date: Annotated[
        date,
        Field(description="First day of the analysis range, UTC.", examples=["2026-12-01"]),
    ]
    end_date: Annotated[
        date,
        Field(
            description=(
                "Last day of the analysis range, UTC, inclusive. Real and "
                "hybrid modes reject end dates inside the archive lag."
            ),
            examples=["2026-12-07"],
        ),
    ]
    resolution_meters: Annotated[
        int,
        Field(
            ge=100,
            le=1000,
            description="Grid cell size in metres.",
            examples=[500],
        ),
    ]
    data_mode: Annotated[
        DataMode | None,
        Field(
            default=None,
            description=(
                "real is archive data only, synthetic is generated and "
                "labelled, hybrid is the real baseline plus labelled "
                "synthetic spatial variation. Omitted uses the configured "
                "provider."
            ),
            examples=["hybrid"],
        ),
    ]

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return _clean_name(value)


class AnalysisResponse(CamelModel):
    id: Annotated[uuid.UUID, Field(examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"])]
    name: Annotated[str, Field(examples=[_NAME_EXAMPLE])]
    area_id: Annotated[uuid.UUID, Field(examples=["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"])]
    status: Annotated[
        AnalysisStatus,
        Field(description="queued, running, succeeded, or failed. Terminal states never change."),
    ]
    stage: Annotated[
        AnalysisStage,
        Field(
            description=(
                "Pipeline stage: queued, gridding, fetching, classifying, "
                "persisting, completed, or failed. A stage name, not a "
                "percentage."
            )
        ),
    ]
    data_mode: DataMode
    start_date: Annotated[date, Field(examples=["2026-12-01"])]
    end_date: Annotated[date, Field(examples=["2026-12-07"])]
    resolution_meters: Annotated[int, Field(examples=[500])]
    retry_count: Annotated[
        int, Field(description="Automatic retries already used for transient failures.")
    ]
    error_code: Annotated[
        str | None,
        Field(description="Catalogue error code when failed or awaiting retry, else null."),
    ]
    error_message: Annotated[str | None, Field(description="Safe to display; else null.")]
    created_at: Annotated[UtcDatetime, Field(examples=["2026-12-28T06:31:00Z"])]
    updated_at: Annotated[UtcDatetime, Field(examples=["2026-12-28T06:31:00Z"])]
    started_at: Annotated[UtcDatetime | None, Field(description="Null until first claimed.")]
    completed_at: Annotated[UtcDatetime | None, Field(description="Null until terminal.")]


class BandCounts(CamelModel):
    low: int
    moderate: int
    high: int
    very_high: int


class AnalysisStatistics(CamelModel):
    mean_celsius: Annotated[float, Field(description="Area-weighted mean of cell means, Celsius.")]
    min_celsius: Annotated[float, Field(description="Coldest hourly value in any cell.")]
    max_celsius: Annotated[float, Field(description="Hottest hourly value in any cell.")]
    cell_count: int
    band_counts: BandCounts


class AnalysisProvenance(CamelModel):
    provider: Annotated[str, Field(examples=["hybrid"])]
    data_mode: DataMode
    dataset: Annotated[
        str,
        Field(examples=["Open-Meteo Historical Weather API (ERA5) + heatscope-synthetic-v1"]),
    ]
    retrieved_at: UtcDatetime
    start_date: date
    end_date: date
    contains_synthetic: Annotated[
        bool,
        Field(description="True when any part of the result is generated, never hidden."),
    ]
    source_resolution_meters: Annotated[
        int,
        Field(
            description=(
                "Resolution of the underlying source: the archive grid for "
                "real/hybrid, the analysis resolution for synthetic."
            ),
            examples=[25000],
        ),
    ]
    synthetic_seed: int | None
    synthetic_version: int | None
    attribution: str | None
    cache_hit: Annotated[
        bool, Field(description="True when the real baseline came from the Redis cache.")
    ]
    observation_count: Annotated[
        int | None,
        Field(
            default=None,
            description=(
                "Hourly observations summarised per cell. Null only on "
                "analyses completed before this field was recorded."
            ),
            examples=[168],
        ),
    ]


class CellGeometry(CamelModel):
    type: Literal["Polygon", "MultiPolygon"]
    coordinates: list[Any]


class CellProperties(CamelModel):
    cell_index: int
    row: Annotated[int, Field(description="Absolute UTM grid row, increasing northward.")]
    column: Annotated[int, Field(description="Absolute UTM grid column.")]
    center_longitude: float
    center_latitude: float
    mean_celsius: float
    min_celsius: float
    max_celsius: float
    heat_band: HeatBand
    contains_synthetic: bool
    area_km2: float


class CellFeature(CamelModel):
    type: Literal["Feature"]
    geometry: CellGeometry
    properties: CellProperties


class HeatmapFeatureCollection(CamelModel):
    type: Literal["FeatureCollection"]
    features: list[CellFeature]


class AnalysisResultsResponse(CamelModel):
    analysis_id: uuid.UUID
    status: AnalysisStatus
    data_mode: DataMode
    statistics: AnalysisStatistics
    provenance: AnalysisProvenance
    heatmap: HeatmapFeatureCollection
