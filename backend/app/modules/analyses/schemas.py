import uuid
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, StrictInt, field_validator, model_validator

from app.core.schemas import CamelModel, RequestModel, UtcDatetime
from app.geospatial.classification import HeatBand
from app.integrations.weather.provider import DataMode
from app.modules.analyses.models import AnalysisStage, AnalysisStatus

AnalysisSort = Literal["createdAt", "-createdAt", "name", "-name", "status", "-status"]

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
                    "startDate": "2026-11-01",
                    "endDate": "2026-11-07",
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
        Field(
            description="First day of the analysis range, UTC. Not before 1940-01-01.",
            examples=["2026-11-01"],
        ),
    ]
    end_date: Annotated[
        date,
        Field(
            description=(
                "Last day of the analysis range, UTC, inclusive. Real and "
                "hybrid modes reject end dates inside the archive lag."
            ),
            examples=["2026-11-07"],
        ),
    ]
    resolution_meters: Annotated[
        StrictInt,
        Field(
            ge=100,
            le=1000,
            description=(
                "Grid cell size in metres. A whole number; strings and floats are rejected."
            ),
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
    start_date: Annotated[date, Field(examples=["2026-11-01"])]
    end_date: Annotated[date, Field(examples=["2026-11-07"])]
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
    started_at: Annotated[
        UtcDatetime | None,
        Field(
            description=(
                "Start of the most recent attempt. Null until first claimed "
                "and while queued awaiting a retry."
            )
        ),
    ]
    completed_at: Annotated[
        UtcDatetime | None,
        Field(description="When the analysis reached a terminal state; null until then."),
    ]


class BandCounts(CamelModel):
    # Cell counts, not area shares: clipped edge cells cover less ground
    # than full cells, so these must not be read as proportions of area.
    low: Annotated[int, Field(description="Number of cells in the low band, not an area share.")]
    moderate: Annotated[
        int, Field(description="Number of cells in the moderate band, not an area share.")
    ]
    high: Annotated[int, Field(description="Number of cells in the high band, not an area share.")]
    very_high: Annotated[
        int, Field(description="Number of cells in the very_high band, not an area share.")
    ]


class HeatThresholds(CamelModel):
    """Band edges in force when an analysis was classified.

    Recorded with the statistics so results stay truthful if the configured
    thresholds are tuned later. Edges are inclusive at the bottom: a cell
    mean equal to moderate_celsius is moderate, not low.
    """

    moderate_celsius: Annotated[
        float,
        Field(
            description="Cell means at or above this are at least moderate; below it, low.",
            examples=[30.0],
            allow_inf_nan=False,
        ),
    ]
    high_celsius: Annotated[
        float,
        Field(
            description="Cell means at or above this are at least high.",
            examples=[33.0],
            allow_inf_nan=False,
        ),
    ]
    very_high_celsius: Annotated[
        float,
        Field(
            description="Cell means at or above this are very high.",
            examples=[36.0],
            allow_inf_nan=False,
        ),
    ]

    @model_validator(mode="after")
    def thresholds_increase(self) -> "HeatThresholds":
        if not self.moderate_celsius < self.high_celsius < self.very_high_celsius:
            raise ValueError("heat thresholds must increase: moderate < high < very high")
        return self


class AnalysisStatistics(CamelModel):
    mean_celsius: Annotated[float, Field(description="Area-weighted mean of cell means, Celsius.")]
    min_celsius: Annotated[
        float,
        Field(
            description=(
                "Minimum of the per-cell minima, Celsius. Synthetic and "
                "hybrid cells include the labelled synthetic offset, so "
                "this is not necessarily a directly observed hourly value."
            )
        ),
    ]
    max_celsius: Annotated[
        float,
        Field(
            description=(
                "Maximum of the per-cell maxima, Celsius. Synthetic and "
                "hybrid cells include the labelled synthetic offset, so "
                "this is not necessarily a directly observed hourly value."
            )
        ),
    ]
    cell_count: int
    band_counts: Annotated[
        BandCounts,
        Field(description="Cells per heat band, by count rather than area share."),
    ]
    heat_thresholds: Annotated[
        HeatThresholds | None,
        Field(
            default=None,
            description=(
                "Heat-band thresholds in force when this analysis was "
                "classified. Null only on analyses completed before "
                "thresholds were recorded; clients must not assume the "
                "current configured defaults for those."
            ),
        ),
    ]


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


class AnalysisExportCell(CamelModel):
    cell_index: int
    row: int
    column: int
    center_longitude: float
    center_latitude: float
    mean_celsius: float
    min_celsius: float
    max_celsius: float
    heat_band: HeatBand
    contains_synthetic: bool
    area_km2: float
    geometry: CellGeometry


class AnalysisExportResponse(CamelModel):
    """JSON export document: the download body itself, not the envelope."""

    analysis: AnalysisResponse
    statistics: AnalysisStatistics
    provenance: AnalysisProvenance
    cells: list[AnalysisExportCell]
