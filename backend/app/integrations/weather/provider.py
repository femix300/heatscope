import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any, Protocol

from app.core.errors import InvalidDateRangeError, LimitExceededError, ValidationAppError

Clock = Callable[[], datetime]

# ERA5 begins in 1940; earlier ranges can never return data, in any mode.
EARLIEST_START_DATE = date(1940, 1, 1)


def utc_now() -> datetime:
    return datetime.now(UTC)


class DataMode(StrEnum):
    REAL = "real"
    SYNTHETIC = "synthetic"
    HYBRID = "hybrid"


@dataclass(frozen=True)
class CellRef:
    """A grid cell centre a provider is asked to produce a temperature for."""

    index: int
    longitude: float
    latitude: float


@dataclass(frozen=True)
class WeatherRequest:
    cells: tuple[CellRef, ...]
    start_date: date
    end_date: date


@dataclass(frozen=True)
class TemperatureSummary:
    """Hourly temperature_2m aggregated over the requested range, Celsius."""

    mean_celsius: float
    min_celsius: float
    max_celsius: float
    observation_count: int

    def shifted(self, offset_celsius: float) -> "TemperatureSummary":
        return TemperatureSummary(
            mean_celsius=round(self.mean_celsius + offset_celsius, 4),
            min_celsius=round(self.min_celsius + offset_celsius, 4),
            max_celsius=round(self.max_celsius + offset_celsius, 4),
            observation_count=self.observation_count,
        )


@dataclass(frozen=True)
class Provenance:
    """Where a temperature came from. A result without this is unfinished."""

    provider: str
    data_mode: DataMode
    dataset: str
    retrieved_at: datetime
    start_date: date
    end_date: date
    contains_synthetic: bool
    source_resolution_meters: int | None = None
    synthetic_seed: int | None = None
    synthetic_version: int | None = None
    attribution: str | None = None
    cache_hit: bool = False


@dataclass(frozen=True)
class CellTemperature:
    cell_index: int
    longitude: float
    latitude: float
    summary: TemperatureSummary
    provenance: Provenance


class WeatherDataProvider(Protocol):
    async def fetch_cell_temperatures(self, request: WeatherRequest) -> tuple[CellTemperature, ...]:
        """Return one temperature summary per requested cell, in request order."""
        ...


def validate_request(
    request: WeatherRequest, *, max_days: int, max_cells: int, today: date | None = None
) -> None:
    if not request.cells:
        raise ValidationAppError("At least one grid cell is required.")
    if len(request.cells) > max_cells:
        raise LimitExceededError(f"Requested {len(request.cells)} cells; the limit is {max_cells}.")
    indexes = [cell.index for cell in request.cells]
    if len(set(indexes)) != len(indexes):
        raise ValidationAppError("Grid cell indexes must be unique.")
    for cell in request.cells:
        if not -180 <= cell.longitude <= 180 or not -90 <= cell.latitude <= 90:
            raise ValidationAppError("Cell coordinates must be within longitude/latitude range.")
        if not math.isfinite(cell.longitude) or not math.isfinite(cell.latitude):
            raise ValidationAppError("Cell coordinates must be finite.")
    if request.start_date < EARLIEST_START_DATE:
        raise InvalidDateRangeError(
            f"Start date must not be before {EARLIEST_START_DATE.isoformat()}."
        )
    if request.end_date < request.start_date:
        raise InvalidDateRangeError("End date must not be before start date.")
    # Historical data cannot exist for future dates; reject as a validation
    # error here instead of letting it surface as a provider outage later.
    if request.end_date > (today or datetime.now(UTC).date()):
        raise InvalidDateRangeError("End date must not be in the future.")
    days = (request.end_date - request.start_date).days + 1
    if days > max_days:
        raise InvalidDateRangeError(f"Date range is {days} days; the limit is {max_days} days.")


def summarize(values: Sequence[float]) -> TemperatureSummary:
    if not values:
        raise ValidationAppError("No temperature observations to summarise.")
    return TemperatureSummary(
        mean_celsius=round(sum(values) / len(values), 4),
        min_celsius=round(min(values), 4),
        max_celsius=round(max(values), 4),
        observation_count=len(values),
    )


def provenance_payload(
    provenance: Provenance, resolution_meters: int, observation_count: int
) -> dict[str, Any]:
    """The one wire shape for provenance, shared by analyses and alerts."""
    return {
        "provider": provenance.provider,
        "dataMode": provenance.data_mode.value,
        "dataset": provenance.dataset,
        "retrievedAt": provenance.retrieved_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "startDate": provenance.start_date.isoformat(),
        "endDate": provenance.end_date.isoformat(),
        "containsSynthetic": provenance.contains_synthetic,
        # Synthetic cells are generated at the requested resolution; real and
        # hybrid carry the archive grid resolution from the provider.
        "sourceResolutionMeters": (
            provenance.source_resolution_meters
            if provenance.source_resolution_meters is not None
            else resolution_meters
        ),
        "syntheticSeed": provenance.synthetic_seed,
        "syntheticVersion": provenance.synthetic_version,
        "attribution": provenance.attribution,
        "cacheHit": provenance.cache_hit,
        "observationCount": observation_count,
    }
