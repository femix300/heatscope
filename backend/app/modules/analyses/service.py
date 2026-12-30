import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import MultiPolygon, Point, Polygon, mapping, shape
from sqlalchemy.exc import IntegrityError, InterfaceError, OperationalError

from app.core.config import Settings, WeatherProviderName
from app.core.errors import (
    AppError,
    ErrorDetail,
    IdempotencyConflictError,
    InternalAppError,
    InvalidDateRangeError,
    InvalidStateError,
    LimitExceededError,
    NotFoundError,
    ProviderUnavailableError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.core.pagination import PaginationParams
from app.db.session import UnitOfWork
from app.geospatial.classification import HeatBand, HeatThresholds, classify_temperature
from app.geospatial.geometry import validate_polygon
from app.geospatial.grid import estimate_grid_cells, generate_grid
from app.integrations.weather.provider import (
    EARLIEST_START_DATE,
    CellRef,
    Clock,
    DataMode,
    Provenance,
    WeatherDataProvider,
    WeatherRequest,
    utc_now,
)
from app.modules.analyses.models import Analysis, AnalysisCell, AnalysisStage, AnalysisStatus
from app.modules.analyses.repository import SORT_FIELDS, AnalysisRepository
from app.modules.areas.repository import AreaRepository

logger = get_logger("app.analyses")

EnqueueAnalysis = Callable[[uuid.UUID], None]
ProviderFactory = Callable[[DataMode], WeatherDataProvider]

_PROVIDER_TO_MODE = {
    WeatherProviderName.OPEN_METEO: DataMode.REAL,
    WeatherProviderName.SYNTHETIC: DataMode.SYNTHETIC,
    WeatherProviderName.HYBRID: DataMode.HYBRID,
}


@dataclass(frozen=True)
class AnalysisConfig:
    max_area_km2: float
    max_vertices: int
    max_date_range_days: int
    min_resolution_meters: int
    max_resolution_meters: int
    max_grid_cells: int
    archive_lag_days: int
    max_retries: int
    max_concurrent_per_user: int
    default_mode: DataMode
    thresholds: HeatThresholds

    @classmethod
    def from_settings(cls, settings: Settings) -> "AnalysisConfig":
        return cls(
            max_area_km2=settings.analysis_max_area_km2,
            max_vertices=settings.analysis_max_polygon_vertices,
            max_date_range_days=settings.analysis_max_date_range_days,
            min_resolution_meters=settings.analysis_min_resolution_meters,
            max_resolution_meters=settings.analysis_max_resolution_meters,
            max_grid_cells=settings.analysis_max_grid_cells,
            archive_lag_days=settings.open_meteo_archive_lag_days,
            max_retries=settings.analysis_max_retries,
            max_concurrent_per_user=settings.analysis_max_concurrent_per_user,
            default_mode=_PROVIDER_TO_MODE[settings.weather_provider],
            thresholds=HeatThresholds(
                moderate_celsius=settings.heat_threshold_moderate_c,
                high_celsius=settings.heat_threshold_high_c,
                very_high_celsius=settings.heat_threshold_very_high_c,
            ),
        )


@dataclass(frozen=True)
class AnalysisResult:
    id: uuid.UUID
    name: str
    area_id: uuid.UUID
    status: str
    stage: str
    data_mode: str
    start_date: date
    end_date: date
    resolution_meters: int
    retry_count: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


@dataclass(frozen=True)
class AnalysisCellResult:
    cell_index: int
    row: int
    column: int
    geometry: dict[str, Any]
    center_longitude: float
    center_latitude: float
    mean_celsius: float
    min_celsius: float
    max_celsius: float
    heat_band: str
    area_km2: float


@dataclass(frozen=True)
class AnalysisResults:
    analysis: AnalysisResult
    statistics: dict[str, Any]
    provenance: dict[str, Any]
    cells: tuple[AnalysisCellResult, ...]


class ExecutionOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    RETRY_SCHEDULED = "retry_scheduled"
    NOT_CLAIMED = "not_claimed"


@dataclass(frozen=True)
class ExecutionResult:
    outcome: ExecutionOutcome
    retry_count: int = 0


def is_retryable(error: AppError) -> bool:
    """Only transient failures retry.

    That covers provider outages, archive data that is not published yet,
    and infrastructure failures the service translates to a retryable
    provider error (worker soft time limit, database connection loss).
    Validation, geometry, and limit failures fail identically on every
    attempt, so retrying them only delays the answer.
    """
    return isinstance(error, ProviderUnavailableError) and error.retryable


def _to_result(analysis: Analysis) -> AnalysisResult:
    return AnalysisResult(
        id=analysis.id,
        name=analysis.name,
        area_id=analysis.area_id,
        status=analysis.status,
        stage=analysis.stage,
        data_mode=analysis.data_mode,
        start_date=analysis.start_date,
        end_date=analysis.end_date,
        resolution_meters=analysis.resolution_meters,
        retry_count=analysis.retry_count,
        error_code=analysis.error_code,
        error_message=analysis.error_message,
        created_at=analysis.created_at,
        updated_at=analysis.updated_at,
        started_at=analysis.started_at,
        completed_at=analysis.completed_at,
    )


def _lists(value: Any) -> Any:
    if isinstance(value, tuple | list):
        return [_lists(item) for item in value]
    return value


def _payload_hash(
    name: str,
    area_id: uuid.UUID,
    start_date: date,
    end_date: date,
    resolution_meters: int,
    data_mode: DataMode,
) -> str:
    canonical = json.dumps(
        {
            "name": name,
            "areaId": str(area_id),
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "resolutionMeters": resolution_meters,
            "dataMode": data_mode.value,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _provenance_payload(
    provenance: Provenance, resolution_meters: int, observation_count: int
) -> dict[str, Any]:
    return {
        "provider": provenance.provider,
        "dataMode": provenance.data_mode.value,
        "dataset": provenance.dataset,
        "retrievedAt": provenance.retrieved_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "startDate": provenance.start_date.isoformat(),
        "endDate": provenance.end_date.isoformat(),
        "containsSynthetic": provenance.contains_synthetic,
        # Synthetic cells are generated at the analysis resolution; real and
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


class AnalysisService:
    def __init__(
        self,
        *,
        analyses: AnalysisRepository,
        areas: AreaRepository,
        unit_of_work: UnitOfWork,
        config: AnalysisConfig,
        enqueue: EnqueueAnalysis,
        provider_factory: ProviderFactory,
        clock: Clock = utc_now,
        close: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._analyses = analyses
        self._areas = areas
        self._uow = unit_of_work
        self._config = config
        self._enqueue = enqueue
        self._provider_factory = provider_factory
        self._clock = clock
        self._close = close

    async def aclose(self) -> None:
        # Releases per-service resources (the weather cache Redis client);
        # the composition root owns calling this exactly once.
        if self._close is not None:
            await self._close()

    async def submit(
        self,
        owner_id: uuid.UUID,
        *,
        name: str,
        area_id: uuid.UUID,
        start_date: date,
        end_date: date,
        resolution_meters: int,
        data_mode: DataMode | None,
        idempotency_key: str | None,
    ) -> tuple[AnalysisResult, bool]:
        # Replay is resolved before validation and quota: a retry of an
        # accepted submission must return the original even if the config
        # default mode changed, the dates have aged into the archive lag,
        # or the user is now at the concurrency cap. An omitted mode means
        # the mode the original was accepted with, not today's default.
        if idempotency_key is not None:
            existing = await self._analyses.get_by_idempotency_key(owner_id, idempotency_key)
            if existing is not None:
                replay_mode = data_mode or DataMode(existing.data_mode)
                payload_hash = _payload_hash(
                    name, area_id, start_date, end_date, resolution_meters, replay_mode
                )
                return self._replay(existing, payload_hash), False

        mode = data_mode or self._config.default_mode
        self._validate_submission(start_date, end_date, resolution_meters, mode)
        payload_hash = _payload_hash(name, area_id, start_date, end_date, resolution_meters, mode)

        area = await self._areas.get_by_id_for_owner(area_id, owner_id)
        if area is None:
            raise NotFoundError("Area was not found.")
        polygon = to_shape(area.geometry)
        if not isinstance(polygon, Polygon):
            raise NotFoundError("Area was not found.")
        # The stored geometry is re-validated and snapshotted at submission:
        # area/vertex caps are enforced before enqueue, and editing the area
        # afterwards does not change what this analysis measures. Shapely
        # mapping yields tuples, which the GeoJSON validator rejects as
        # non-list positions, so coordinates are normalised to lists.
        stored = mapping(polygon)
        validated = validate_polygon(
            {"type": stored["type"], "coordinates": _lists(stored["coordinates"])},
            self._config.max_vertices,
            self._config.max_area_km2,
        )
        # Cheap bounding-grid pre-check: oversized work is rejected here,
        # not after grid generation in the worker.
        estimate_grid_cells(
            validated.polygon,
            resolution_meters,
            min_resolution_meters=self._config.min_resolution_meters,
            max_resolution_meters=self._config.max_resolution_meters,
            max_cells=self._config.max_grid_cells,
        )
        snapshot = mapping(validated.polygon)
        area_geometry = {
            "type": snapshot["type"],
            "coordinates": _lists(snapshot["coordinates"]),
        }

        # The per-owner lock serialises the quota count and the insert, so
        # concurrent submissions cannot both pass under the cap.
        await self._analyses.lock_owner(owner_id)
        if idempotency_key is not None:
            # A concurrent twin may have committed while this submission
            # waited on the lock; it replays instead of consuming quota.
            existing = await self._analyses.get_by_idempotency_key(owner_id, idempotency_key)
            if existing is not None:
                result = self._replay(existing, payload_hash)
                await self._uow.rollback()
                return result, False
        active = await self._analyses.count_active(owner_id)
        if active >= self._config.max_concurrent_per_user:
            await self._uow.rollback()
            raise LimitExceededError(
                f"You already have {active} analyses queued or running; "
                f"the limit is {self._config.max_concurrent_per_user}. "
                "Wait for one to finish before submitting another."
            )

        analysis = Analysis(
            id=uuid.uuid4(),
            owner_id=owner_id,
            area_id=area_id,
            name=name,
            status=AnalysisStatus.QUEUED,
            stage=AnalysisStage.QUEUED,
            data_mode=mode.value,
            start_date=start_date,
            end_date=end_date,
            resolution_meters=resolution_meters,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash if idempotency_key is not None else None,
            retry_count=0,
            queued_at=self._clock(),
            area_geometry=area_geometry,
        )
        try:
            created = await self._analyses.create(analysis)
            await self._uow.commit()
        except IntegrityError:
            # Two concurrent submissions with one key: the unique index
            # decides, and the loser replays the winner instead of erroring.
            await self._uow.rollback()
            if idempotency_key is None:
                raise
            existing = await self._analyses.get_by_idempotency_key(owner_id, idempotency_key)
            if existing is None:
                raise
            return self._replay(existing, payload_hash), False

        # The row is committed before enqueueing, so a worker can never pick
        # up a task for a job that does not exist. If enqueueing fails the
        # row stays queued and the sweeper re-enqueues it; the client still
        # holds a job ID it can poll.
        try:
            self._enqueue(created.id)
        except Exception:
            logger.warning(
                "analysis_enqueue_failed",
                extra={"event": "analysis_enqueue_failed", "analysis_id": str(created.id)},
            )
        logger.info(
            "analysis_submitted",
            extra={
                "event": "analysis_submitted",
                "analysis_id": str(created.id),
                "owner_id": str(owner_id),
                "data_mode": mode.value,
            },
        )
        return _to_result(created), True

    def _replay(self, existing: Analysis, payload_hash: str) -> AnalysisResult:
        if existing.payload_hash != payload_hash:
            raise IdempotencyConflictError()
        return _to_result(existing)

    def _validate_submission(
        self, start_date: date, end_date: date, resolution_meters: int, mode: DataMode
    ) -> None:
        if not (
            self._config.min_resolution_meters
            <= resolution_meters
            <= self._config.max_resolution_meters
        ):
            raise ValidationAppError(
                details=[
                    ErrorDetail(
                        field="resolutionMeters",
                        issue=(
                            f"Resolution must be between "
                            f"{self._config.min_resolution_meters} and "
                            f"{self._config.max_resolution_meters} metres."
                        ),
                    )
                ]
            )
        if start_date < EARLIEST_START_DATE:
            raise InvalidDateRangeError(
                f"Start date must not be before {EARLIEST_START_DATE.isoformat()}; "
                "the archive begins in 1940."
            )
        if end_date < start_date:
            raise InvalidDateRangeError("End date must not be before start date.")
        days = (end_date - start_date).days + 1
        if days > self._config.max_date_range_days:
            raise InvalidDateRangeError(
                f"Date range is {days} days; the limit is {self._config.max_date_range_days} days."
            )
        today = self._clock().date()
        if end_date > today:
            raise InvalidDateRangeError("End date must not be in the future.")
        if mode is not DataMode.SYNTHETIC:
            latest_available = today - timedelta(days=self._config.archive_lag_days)
            if end_date > latest_available:
                raise InvalidDateRangeError(
                    "Real archive data is not available that recently; the "
                    f"latest available end date is {latest_available.isoformat()}."
                )

    async def list_analyses(
        self,
        owner_id: uuid.UUID,
        pagination: PaginationParams,
        sort: str,
        *,
        status: AnalysisStatus | None = None,
        area_id: uuid.UUID | None = None,
    ) -> tuple[list[AnalysisResult], int]:
        if sort not in SORT_FIELDS:
            raise ValidationAppError(
                details=[
                    ErrorDetail(
                        field="sort",
                        issue=f"sort must be one of: {', '.join(sorted(SORT_FIELDS))}.",
                    )
                ]
            )
        analyses, total = await self._analyses.list_for_owner(
            owner_id,
            pagination.offset,
            pagination.limit,
            sort,
            status=status,
            area_id=area_id,
        )
        return [_to_result(analysis) for analysis in analyses], total

    async def get_analysis(self, owner_id: uuid.UUID, analysis_id: uuid.UUID) -> AnalysisResult:
        return _to_result(await self._get_owned(owner_id, analysis_id))

    async def get_results(self, owner_id: uuid.UUID, analysis_id: uuid.UUID) -> AnalysisResults:
        analysis = await self._get_owned(owner_id, analysis_id)
        if analysis.status != AnalysisStatus.SUCCEEDED:
            raise InvalidStateError(
                f"Analysis is {analysis.status}; results are available after it succeeds.",
                details=[ErrorDetail(field="status", issue=analysis.status)],
            )
        cells = await self._analyses.list_cells(analysis_id)
        return AnalysisResults(
            analysis=_to_result(analysis),
            statistics=analysis.statistics or {},
            provenance=analysis.provenance or {},
            cells=tuple(self._cell_result(cell) for cell in cells),
        )

    @staticmethod
    def _cell_result(cell: AnalysisCell) -> AnalysisCellResult:
        center = to_shape(cell.center)
        if not isinstance(center, Point):
            raise InternalAppError()
        return AnalysisCellResult(
            cell_index=cell.cell_index,
            row=cell.grid_row,
            column=cell.grid_column,
            geometry=dict(mapping(to_shape(cell.geometry))),
            center_longitude=round(center.x, 7),
            center_latitude=round(center.y, 7),
            mean_celsius=cell.mean_celsius,
            min_celsius=cell.min_celsius,
            max_celsius=cell.max_celsius,
            heat_band=cell.heat_band,
            area_km2=cell.area_km2,
        )

    async def _get_owned(self, owner_id: uuid.UUID, analysis_id: uuid.UUID) -> Analysis:
        # Ownership is part of the query, so another user's analysis reads
        # as missing, exactly like areas.
        analysis = await self._analyses.get_by_id_for_owner(analysis_id, owner_id)
        if analysis is None:
            raise NotFoundError("Analysis was not found.")
        return analysis

    async def execute(self, analysis_id: uuid.UUID) -> ExecutionResult:
        # A fresh fencing token per attempt: every transition below must
        # present it, so an attempt that lost its claim to the sweeper
        # cannot fail, requeue, or complete a row a newer attempt owns.
        attempt_token = uuid.uuid4()
        if not await self._analyses.claim(analysis_id, self._clock(), attempt_token):
            await self._uow.rollback()
            return ExecutionResult(ExecutionOutcome.NOT_CLAIMED)
        await self._uow.commit()
        try:
            retry_count = await self._run_pipeline(analysis_id, attempt_token)
            return ExecutionResult(ExecutionOutcome.SUCCEEDED, retry_count=retry_count)
        except SoftTimeLimitExceeded:
            # Celery stops the task at the soft limit; that is a transient
            # infrastructure failure, so the row requeues with backoff
            # instead of sitting in running until the sweeper notices.
            return await self._handle_failure(
                analysis_id,
                ProviderUnavailableError(
                    "Analysis exceeded its worker time limit.", retryable=True
                ),
                attempt_token,
            )
        except (OperationalError, InterfaceError):
            logger.exception(
                "analysis_execution_failed",
                extra={"event": "analysis_execution_failed", "analysis_id": str(analysis_id)},
            )
            return await self._handle_failure(
                analysis_id,
                ProviderUnavailableError(
                    "Analysis infrastructure was temporarily unavailable.", retryable=True
                ),
                attempt_token,
            )
        except AppError as error:
            return await self._handle_failure(analysis_id, error, attempt_token)
        except Exception:
            logger.exception(
                "analysis_execution_failed",
                extra={"event": "analysis_execution_failed", "analysis_id": str(analysis_id)},
            )
            return await self._handle_failure(analysis_id, InternalAppError(), attempt_token)

    async def _run_pipeline(self, analysis_id: uuid.UUID, attempt_token: uuid.UUID) -> int:
        analysis = await self._analyses.get_by_id(analysis_id)
        if analysis is None:
            raise NotFoundError("Analysis was not found.")
        if analysis.attempt_token != attempt_token:
            raise InvalidStateError("Analysis is no longer owned by this attempt.")
        # The submission snapshot is what the analysis measures; the live
        # area is only a fallback for rows submitted before snapshots.
        # Either way the geometry is re-validated, never assumed valid.
        if analysis.area_geometry is not None:
            stored_geometry: dict[str, Any] = {
                "type": analysis.area_geometry.get("type"),
                "coordinates": _lists(analysis.area_geometry.get("coordinates")),
            }
        else:
            area = await self._areas.get_by_id_for_owner(analysis.area_id, analysis.owner_id)
            if area is None:
                raise NotFoundError("Area was not found.")
            stored = mapping(to_shape(area.geometry))
            # Shapely mapping yields tuples, which the GeoJSON validator
            # rejects as non-list positions, so coordinates become lists.
            stored_geometry = {
                "type": stored["type"],
                "coordinates": _lists(stored["coordinates"]),
            }
        validated = validate_polygon(
            stored_geometry,
            self._config.max_vertices,
            self._config.max_area_km2,
        )

        grid = generate_grid(
            validated.polygon,
            analysis.resolution_meters,
            min_resolution_meters=self._config.min_resolution_meters,
            max_resolution_meters=self._config.max_resolution_meters,
            max_cells=self._config.max_grid_cells,
        )
        await self._set_stage(analysis_id, AnalysisStage.FETCHING, attempt_token)

        provider = self._provider_factory(DataMode(analysis.data_mode))
        temperatures = await provider.fetch_cell_temperatures(
            WeatherRequest(
                cells=tuple(
                    CellRef(
                        index=cell.index,
                        longitude=cell.center_longitude,
                        latitude=cell.center_latitude,
                    )
                    for cell in grid
                ),
                start_date=analysis.start_date,
                end_date=analysis.end_date,
            )
        )
        by_index = {temperature.cell_index: temperature for temperature in temperatures}
        if set(by_index) != {cell.index for cell in grid} or len(temperatures) != len(grid):
            raise ProviderUnavailableError(
                "Weather provider returned an incomplete set of cells.", retryable=False
            )
        # One provenance is persisted for the whole analysis, so every cell
        # must actually share it and it must describe this analysis;
        # otherwise the stored provenance would mislabel some cells.
        provenance = temperatures[0].provenance
        observation_count = temperatures[0].summary.observation_count
        if (
            any(temperature.provenance != provenance for temperature in temperatures)
            or any(
                temperature.summary.observation_count != observation_count
                for temperature in temperatures
            )
            or provenance.data_mode.value != analysis.data_mode
            or provenance.start_date != analysis.start_date
            or provenance.end_date != analysis.end_date
        ):
            raise ProviderUnavailableError(
                "Weather provider returned inconsistent provenance.", retryable=False
            )
        await self._set_stage(analysis_id, AnalysisStage.CLASSIFYING, attempt_token)

        cells: list[AnalysisCell] = []
        band_counts = {"low": 0, "moderate": 0, "high": 0, "veryHigh": 0}
        weighted_mean_total = 0.0
        total_area = 0.0
        for grid_cell in grid:
            temperature = by_index[grid_cell.index]
            band = classify_temperature(temperature.summary.mean_celsius, self._config.thresholds)
            band_counts["veryHigh" if band is HeatBand.VERY_HIGH else band.value] += 1
            weighted_mean_total += temperature.summary.mean_celsius * grid_cell.area_km2
            total_area += grid_cell.area_km2
            geometry = shape(grid_cell.geometry)
            if isinstance(geometry, MultiPolygon):
                multi_polygon = geometry
            elif isinstance(geometry, Polygon):
                multi_polygon = MultiPolygon([geometry])
            else:
                raise ProviderUnavailableError(
                    "Grid produced a cell geometry that is not polygonal.", retryable=False
                )
            cells.append(
                AnalysisCell(
                    id=uuid.uuid4(),
                    analysis_id=analysis_id,
                    cell_index=grid_cell.index,
                    grid_row=grid_cell.row,
                    grid_column=grid_cell.column,
                    geometry=from_shape(multi_polygon, srid=4326),
                    center=from_shape(
                        Point(grid_cell.center_longitude, grid_cell.center_latitude),
                        srid=4326,
                    ),
                    mean_celsius=temperature.summary.mean_celsius,
                    min_celsius=temperature.summary.min_celsius,
                    max_celsius=temperature.summary.max_celsius,
                    heat_band=band.value,
                    area_km2=grid_cell.area_km2,
                )
            )
        statistics: dict[str, Any] = {
            # Area-weighted, because clipped edge cells cover less ground
            # than full cells and must not count equally.
            "meanCelsius": round(weighted_mean_total / total_area, 4) if total_area else 0.0,
            "minCelsius": round(min(cell.min_celsius for cell in cells), 4),
            "maxCelsius": round(max(cell.max_celsius for cell in cells), 4),
            "cellCount": len(cells),
            "bandCounts": band_counts,
            # Recorded so the legend stays truthful if thresholds are tuned later.
            "heatThresholds": {
                "moderateCelsius": self._config.thresholds.moderate_celsius,
                "highCelsius": self._config.thresholds.high_celsius,
                "veryHighCelsius": self._config.thresholds.very_high_celsius,
            },
        }
        provenance_payload = _provenance_payload(
            provenance, analysis.resolution_meters, observation_count
        )
        await self._set_stage(analysis_id, AnalysisStage.PERSISTING, attempt_token)
        completed = await self._analyses.complete(
            analysis_id,
            cells,
            provenance_payload,
            statistics,
            self._clock(),
            attempt_token,
        )
        if not completed:
            raise InvalidStateError("Analysis is no longer running.")
        await self._uow.commit()
        logger.info(
            "analysis_completed",
            extra={
                "event": "analysis_completed",
                "analysis_id": str(analysis_id),
                "cell_count": len(cells),
                "data_mode": analysis.data_mode,
            },
        )
        return analysis.retry_count

    async def _set_stage(
        self, analysis_id: uuid.UUID, stage: AnalysisStage, attempt_token: uuid.UUID
    ) -> None:
        # A lost claim aborts the pipeline here rather than letting a
        # fenced-out attempt keep working and fail the row at the end.
        if not await self._analyses.set_stage(analysis_id, stage, self._clock(), attempt_token):
            await self._uow.rollback()
            raise InvalidStateError("Analysis is no longer owned by this attempt.")
        await self._uow.commit()

    async def _handle_failure(
        self, analysis_id: uuid.UUID, error: AppError, attempt_token: uuid.UUID
    ) -> ExecutionResult:
        await self._uow.rollback()
        analysis = await self._analyses.get_by_id(analysis_id)
        retry_count = analysis.retry_count if analysis is not None else 0
        if analysis is None or analysis.attempt_token != attempt_token:
            # Another attempt owns the row now; failing or requeueing it
            # would corrupt that attempt's state.
            await self._uow.rollback()
            return ExecutionResult(ExecutionOutcome.NOT_CLAIMED, retry_count=retry_count)
        now = self._clock()
        if is_retryable(error) and retry_count < self._config.max_retries:
            # Matches the Celery retry countdown in the task wrapper; the
            # row itself also records when it becomes claimable again, so
            # an early duplicate delivery cannot run it ahead of backoff.
            backoff_seconds = min(30 * 2**retry_count, 300)
            updated = await self._analyses.requeue_for_retry(
                analysis_id,
                error.code.value,
                error.message,
                now,
                now + timedelta(seconds=backoff_seconds),
                attempt_token,
            )
            if updated is None:
                await self._uow.rollback()
                return ExecutionResult(ExecutionOutcome.NOT_CLAIMED, retry_count=retry_count)
            await self._uow.commit()
            logger.warning(
                "analysis_retry_scheduled",
                extra={
                    "event": "analysis_retry_scheduled",
                    "analysis_id": str(analysis_id),
                    "retry_count": updated,
                    "error_code": error.code.value,
                },
            )
            return ExecutionResult(ExecutionOutcome.RETRY_SCHEDULED, retry_count=updated)
        failed = await self._analyses.fail(
            analysis_id, error.code.value, error.message, now, attempt_token
        )
        if not failed:
            await self._uow.rollback()
            return ExecutionResult(ExecutionOutcome.NOT_CLAIMED, retry_count=retry_count)
        await self._uow.commit()
        logger.warning(
            "analysis_failed",
            extra={
                "event": "analysis_failed",
                "analysis_id": str(analysis_id),
                "error_code": error.code.value,
            },
        )
        return ExecutionResult(ExecutionOutcome.FAILED, retry_count=retry_count)

    async def sweep_stale(self, *, queued_cutoff: datetime, running_cutoff: datetime) -> int:
        """Re-enqueue queued jobs whose task was lost and reset dead workers."""
        now = self._clock()
        reset = await self._analyses.reset_stale_running(
            running_cutoff, now, self._config.max_retries
        )
        await self._uow.commit()
        stale_queued = await self._analyses.claim_stale_queued(queued_cutoff, now, limit=100)
        await self._uow.commit()
        enqueued = 0
        for analysis_id in dict.fromkeys([*reset, *stale_queued]):
            try:
                self._enqueue(analysis_id)
                enqueued += 1
            except Exception:
                logger.warning(
                    "analysis_enqueue_failed",
                    extra={
                        "event": "analysis_enqueue_failed",
                        "analysis_id": str(analysis_id),
                    },
                )
        return enqueued
