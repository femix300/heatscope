import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from celery.exceptions import SoftTimeLimitExceeded
from geoalchemy2.shape import to_shape
from shapely.geometry import mapping
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.core.config import Settings
from app.core.errors import (
    ErrorDetail,
    InvalidGeometryError,
    InvalidStateError,
    LimitExceededError,
    NotFoundError,
    ProviderUnavailableError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.core.pagination import PaginationParams
from app.db.session import UnitOfWork
from app.geospatial.geometry import validate_polygon
from app.geospatial.grid import estimate_grid_cells, generate_grid
from app.integrations.weather.provider import (
    CellRef,
    Clock,
    DataMode,
    WeatherDataProvider,
    WeatherRequest,
    provenance_payload,
    utc_now,
)
from app.modules.areas.repository import AreaRepository
from app.modules.monitoring.models import (
    Alert,
    ComparisonOperator,
    MonitoringMetric,
    MonitoringRule,
)
from app.modules.monitoring.repository import (
    ALERT_SORT_FIELDS,
    RULE_SORT_FIELDS,
    MonitoringRepository,
)
from app.modules.monitoring.schemas import SuppressedReason

logger = get_logger("app.monitoring")

ProviderFactory = Callable[[DataMode], WeatherDataProvider]

_METRIC_LABELS = {
    MonitoringMetric.MEAN_TEMPERATURE: "Mean temperature",
    MonitoringMetric.MAX_TEMPERATURE: "Maximum temperature",
    MonitoringMetric.MIN_TEMPERATURE: "Minimum temperature",
}
_OPERATOR_LABELS = {
    ComparisonOperator.GT: "above",
    ComparisonOperator.GTE: "at or above",
    ComparisonOperator.LT: "below",
    ComparisonOperator.LTE: "at or below",
}


@dataclass(frozen=True)
class MonitoringConfig:
    max_area_km2: float
    max_vertices: int
    min_resolution_meters: int
    max_resolution_meters: int
    max_grid_cells: int
    archive_lag_days: int
    default_cooldown_minutes: int
    max_active_rules_per_user: int = 20
    evaluation_batch_size: int = 50

    @classmethod
    def from_settings(cls, settings: Settings) -> "MonitoringConfig":
        return cls(
            max_area_km2=settings.analysis_max_area_km2,
            max_vertices=settings.analysis_max_polygon_vertices,
            min_resolution_meters=settings.analysis_min_resolution_meters,
            max_resolution_meters=settings.analysis_max_resolution_meters,
            max_grid_cells=settings.analysis_max_grid_cells,
            archive_lag_days=settings.open_meteo_archive_lag_days,
            default_cooldown_minutes=settings.alert_cooldown_minutes,
            max_active_rules_per_user=settings.monitoring_max_active_rules_per_user,
            evaluation_batch_size=settings.monitoring_evaluation_batch_size,
        )


@dataclass(frozen=True)
class MonitoringRuleResult:
    id: uuid.UUID
    name: str
    area_id: uuid.UUID
    area_name: str
    metric: MonitoringMetric
    operator: ComparisonOperator
    threshold_celsius: float
    window_days: int
    data_mode: DataMode
    resolution_meters: int
    cooldown_minutes: int
    is_active: bool
    last_evaluated_at: datetime | None
    last_observed_value_celsius: float | None
    last_window_start: date | None
    last_window_end: date | None
    last_condition_met: bool | None
    last_alert_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class MonitoringRuleChanges:
    fields_set: frozenset[str]
    name: str | None = None
    area_id: uuid.UUID | None = None
    metric: MonitoringMetric | None = None
    operator: ComparisonOperator | None = None
    threshold_celsius: float | None = None
    window_days: int | None = None
    data_mode: DataMode | None = None
    resolution_meters: int | None = None
    cooldown_minutes: int | None = None
    is_active: bool | None = None


@dataclass(frozen=True)
class EvaluationResult:
    rule: MonitoringRuleResult
    window_start: date
    window_end: date
    observed_value_celsius: float
    condition_met: bool
    alert_created: bool
    suppressed_reason: SuppressedReason
    alert_id: uuid.UUID | None
    provenance: dict[str, Any]


@dataclass(frozen=True)
class AlertResult:
    id: uuid.UUID
    rule_id: uuid.UUID
    rule_name: str
    area_id: uuid.UUID
    area_name: str
    metric: MonitoringMetric
    operator: ComparisonOperator
    threshold_celsius: float
    observed_value_celsius: float
    window_start: date
    window_end: date
    data_mode: DataMode
    resolution_meters: int
    contains_synthetic: bool
    provenance: dict[str, Any]
    message: str
    is_read: bool
    read_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class ScheduledEvaluationCounts:
    evaluated: int = 0
    alerts_created: int = 0
    suppressed: int = 0
    failed: int = 0
    skipped: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "evaluated": self.evaluated,
            "alertsCreated": self.alerts_created,
            "suppressed": self.suppressed,
            "failed": self.failed,
            "skipped": self.skipped,
        }


def _rule_result(rule: MonitoringRule, area_name: str) -> MonitoringRuleResult:
    return MonitoringRuleResult(
        id=rule.id,
        name=rule.name,
        area_id=rule.area_id,
        area_name=area_name,
        metric=MonitoringMetric(rule.metric),
        operator=ComparisonOperator(rule.operator),
        threshold_celsius=rule.threshold_celsius,
        window_days=rule.window_days,
        data_mode=DataMode(rule.data_mode),
        resolution_meters=rule.resolution_meters,
        cooldown_minutes=rule.cooldown_minutes,
        is_active=rule.is_active,
        last_evaluated_at=rule.last_evaluated_at,
        last_observed_value_celsius=rule.last_observed_value_celsius,
        last_window_start=rule.last_window_start,
        last_window_end=rule.last_window_end,
        last_condition_met=rule.last_condition_met,
        last_alert_at=rule.last_alert_at,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
    )


def _alert_result(alert: Alert, rule_name: str, area_name: str) -> AlertResult:
    return AlertResult(
        id=alert.id,
        rule_id=alert.rule_id,
        rule_name=rule_name,
        area_id=alert.area_id,
        area_name=area_name,
        metric=MonitoringMetric(alert.metric),
        operator=ComparisonOperator(alert.operator),
        threshold_celsius=alert.threshold_celsius,
        observed_value_celsius=alert.observed_value_celsius,
        window_start=alert.window_start,
        window_end=alert.window_end,
        data_mode=DataMode(alert.data_mode),
        resolution_meters=alert.resolution_meters,
        contains_synthetic=alert.contains_synthetic,
        provenance=alert.provenance,
        message=alert.message,
        is_read=alert.is_read,
        read_at=alert.read_at,
        created_at=alert.created_at,
    )


def _lists(value: Any) -> Any:
    if isinstance(value, tuple | list):
        return [_lists(item) for item in value]
    return value


def _condition_met(operator: ComparisonOperator, observed: float, threshold: float) -> bool:
    if operator is ComparisonOperator.GT:
        return observed > threshold
    if operator is ComparisonOperator.GTE:
        return observed >= threshold
    if operator is ComparisonOperator.LT:
        return observed < threshold
    return observed <= threshold


def _constraint_name(error: IntegrityError) -> str | None:
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)


def _is_area_or_rule_fk(error: IntegrityError) -> bool:
    return _constraint_name(error) in {
        "monitoring_rules_area_id_fkey",
        "alerts_area_id_fkey",
        "alerts_rule_id_fkey",
    }


def _geometry_dict(area: Any) -> dict[str, Any]:
    stored = mapping(to_shape(area.geometry))
    return {"type": stored["type"], "coordinates": _lists(stored["coordinates"])}


def _validate_sort(sort: str, allowed: frozenset[str]) -> None:
    if sort not in allowed:
        raise ValidationAppError(
            details=[
                ErrorDetail(
                    field="sort",
                    issue=f"sort must be one of: {', '.join(sorted(allowed))}.",
                )
            ]
        )


class MonitoringService:
    def __init__(
        self,
        *,
        monitoring: MonitoringRepository,
        areas: AreaRepository,
        unit_of_work: UnitOfWork,
        config: MonitoringConfig,
        provider_factory: ProviderFactory,
        clock: Clock = utc_now,
        close: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._monitoring = monitoring
        self._areas = areas
        self._uow = unit_of_work
        self._config = config
        self._provider_factory = provider_factory
        self._clock = clock
        self._close = close

    async def aclose(self) -> None:
        if self._close is not None:
            await self._close()

    async def create_rule(
        self,
        owner_id: uuid.UUID,
        *,
        name: str,
        area_id: uuid.UUID,
        metric: MonitoringMetric,
        operator: ComparisonOperator,
        threshold_celsius: float,
        window_days: int,
        data_mode: DataMode,
        resolution_meters: int,
        cooldown_minutes: int | None,
        is_active: bool,
    ) -> MonitoringRuleResult:
        area = await self._areas.get_by_id_for_owner(area_id, owner_id)
        if area is None:
            raise NotFoundError("Area was not found.")
        self._validate_grid_feasibility(area, resolution_meters)
        # The per-owner lock serialises the cap count and the insert, so
        # concurrent creates cannot both pass under the active-rule cap.
        await self._monitoring.lock_owner(owner_id)
        if is_active:
            await self._enforce_active_cap(owner_id)
        try:
            rule = await self._monitoring.create_rule(
                MonitoringRule(
                    id=uuid.uuid4(),
                    owner_id=owner_id,
                    area_id=area_id,
                    name=name,
                    metric=metric.value,
                    operator=operator.value,
                    threshold_celsius=threshold_celsius,
                    window_days=window_days,
                    data_mode=data_mode.value,
                    resolution_meters=resolution_meters,
                    cooldown_minutes=(
                        self._config.default_cooldown_minutes
                        if cooldown_minutes is None
                        else cooldown_minutes
                    ),
                    is_active=is_active,
                )
            )
            await self._uow.commit()
        except IntegrityError as error:
            await self._uow.rollback()
            if _is_area_or_rule_fk(error):
                # The area was deleted between the ownership check and
                # the insert; that is the same 404 as a missing area.
                raise NotFoundError("Area was not found.") from error
            raise
        logger.info(
            "monitoring_rule_created",
            extra={
                "event": "monitoring_rule_created",
                "rule_id": str(rule.id),
                "owner_id": str(owner_id),
                "area_id": str(area_id),
            },
        )
        return _rule_result(rule, area.name)

    async def _enforce_active_cap(
        self, owner_id: uuid.UUID, *, exclude_rule_id: uuid.UUID | None = None
    ) -> None:
        active = await self._monitoring.count_active_rules(
            owner_id, exclude_rule_id=exclude_rule_id
        )
        if active >= self._config.max_active_rules_per_user:
            await self._uow.rollback()
            raise LimitExceededError(
                f"You already have {active} active monitoring rules; "
                f"the limit is {self._config.max_active_rules_per_user}. "
                "Pause or delete a rule before activating another."
            )

    def _validate_grid_feasibility(self, area: Any, resolution_meters: int) -> None:
        # Reject an ungriddable rule at write time, not on every scheduled
        # run. Config resolution bounds are checked here too: the schema
        # only knows the canonical 100-1000 m range.
        try:
            validated = validate_polygon(
                _geometry_dict(area), self._config.max_vertices, self._config.max_area_km2
            )
            estimate_grid_cells(
                validated.polygon,
                resolution_meters,
                min_resolution_meters=self._config.min_resolution_meters,
                max_resolution_meters=self._config.max_resolution_meters,
                max_cells=self._config.max_grid_cells,
            )
        except LimitExceededError as error:
            raise ValidationAppError(
                details=[ErrorDetail(field="resolutionMeters", issue=error.message)]
            ) from error
        except InvalidGeometryError as error:
            raise ValidationAppError(
                details=[ErrorDetail(field="areaId", issue=error.message)]
            ) from error

    async def list_rules(
        self,
        owner_id: uuid.UUID,
        pagination: PaginationParams,
        sort: str,
        *,
        is_active: bool | None = None,
        area_id: uuid.UUID | None = None,
    ) -> tuple[list[MonitoringRuleResult], int]:
        _validate_sort(sort, RULE_SORT_FIELDS)
        rows, total = await self._monitoring.list_rules_for_owner(
            owner_id,
            pagination.offset,
            pagination.limit,
            sort,
            is_active=is_active,
            area_id=area_id,
        )
        return [_rule_result(rule, area.name) for rule, area in rows], total

    async def get_rule(self, owner_id: uuid.UUID, rule_id: uuid.UUID) -> MonitoringRuleResult:
        rule, area = await self._get_owned_rule(owner_id, rule_id)
        return _rule_result(rule, area.name)

    async def update_rule(
        self, owner_id: uuid.UUID, rule_id: uuid.UUID, changes: MonitoringRuleChanges
    ) -> MonitoringRuleResult:
        rule, area = await self._get_owned_rule(owner_id, rule_id)
        # Resolve and validate the target before mutating the loaded row:
        # a cap or feasibility failure must leave the rule untouched, and
        # the cap count must not autoflush a half-applied activation.
        target_area = area
        if "area_id" in changes.fields_set and changes.area_id is not None:
            fetched = await self._areas.get_by_id_for_owner(changes.area_id, owner_id)
            if fetched is None:
                raise NotFoundError("Area was not found.")
            target_area = fetched
        target_resolution = (
            changes.resolution_meters
            if "resolution_meters" in changes.fields_set and changes.resolution_meters is not None
            else rule.resolution_meters
        )
        if "area_id" in changes.fields_set or "resolution_meters" in changes.fields_set:
            self._validate_grid_feasibility(target_area, target_resolution)
        if changes.is_active is True and not rule.is_active:
            await self._monitoring.lock_owner(owner_id)
            await self._enforce_active_cap(owner_id, exclude_rule_id=rule.id)
        material_change = False
        if "area_id" in changes.fields_set and changes.area_id is not None:
            if changes.area_id != rule.area_id:
                material_change = True
            rule.area_id = changes.area_id
            area = target_area
        if "name" in changes.fields_set and changes.name is not None:
            rule.name = changes.name
        if "metric" in changes.fields_set and changes.metric is not None:
            material_change = material_change or changes.metric.value != rule.metric
            rule.metric = changes.metric.value
        if "operator" in changes.fields_set and changes.operator is not None:
            material_change = material_change or changes.operator.value != rule.operator
            rule.operator = changes.operator.value
        if "threshold_celsius" in changes.fields_set and changes.threshold_celsius is not None:
            material_change = material_change or changes.threshold_celsius != rule.threshold_celsius
            rule.threshold_celsius = changes.threshold_celsius
        if "window_days" in changes.fields_set and changes.window_days is not None:
            material_change = material_change or changes.window_days != rule.window_days
            rule.window_days = changes.window_days
        if "data_mode" in changes.fields_set and changes.data_mode is not None:
            material_change = material_change or changes.data_mode.value != rule.data_mode
            rule.data_mode = changes.data_mode.value
        if "resolution_meters" in changes.fields_set and changes.resolution_meters is not None:
            material_change = material_change or changes.resolution_meters != rule.resolution_meters
            rule.resolution_meters = changes.resolution_meters
        if "cooldown_minutes" in changes.fields_set and changes.cooldown_minutes is not None:
            rule.cooldown_minutes = changes.cooldown_minutes
        if "is_active" in changes.fields_set and changes.is_active is not None:
            rule.is_active = changes.is_active
        if material_change:
            # The previous evaluation measured a different condition, so it
            # cannot suppress the next breach through cooldown. last_alert_at
            # stays: it records when the user was last actually alerted.
            rule.last_evaluated_at = None
            rule.last_observed_value_celsius = None
            rule.last_window_start = None
            rule.last_window_end = None
            rule.last_condition_met = None
        try:
            updated = await self._monitoring.update_rule(rule)
            await self._uow.commit()
        except StaleDataError as error:
            await self._uow.rollback()
            raise NotFoundError("Monitoring rule was not found.") from error
        except IntegrityError as error:
            await self._uow.rollback()
            if _constraint_name(error) == "monitoring_rules_area_id_fkey":
                raise NotFoundError("Area was not found.") from error
            raise
        return _rule_result(updated, area.name)

    async def delete_rule(self, owner_id: uuid.UUID, rule_id: uuid.UUID) -> None:
        rule, _area = await self._get_owned_rule(owner_id, rule_id)
        try:
            await self._monitoring.delete_rule(rule)
            await self._uow.commit()
        except StaleDataError as error:
            await self._uow.rollback()
            raise NotFoundError("Monitoring rule was not found.") from error

    async def evaluate_rule(self, owner_id: uuid.UUID, rule_id: uuid.UUID) -> EvaluationResult:
        return await self._evaluate(rule_id, owner_id)

    async def evaluate_active_rules(self) -> ScheduledEvaluationCounts:
        # Overlap guard: a second Beat delivery while a run is in flight
        # is skipped whole, not queued behind it. Lock or listing failure
        # propagates and fails the task; the next Beat tick is the retry,
        # so a database outage cannot pile up overlapping retries.
        if not await self._monitoring.acquire_scheduled_lock():
            logger.info(
                "monitoring_evaluation_skipped_overlap",
                extra={"event": "monitoring_evaluation_skipped_overlap"},
            )
            return ScheduledEvaluationCounts(skipped=1)
        try:
            try:
                rule_ids = await self._monitoring.list_active_rule_ids(
                    self._config.evaluation_batch_size
                )
            except BaseException:
                await self._uow.rollback()
                raise
            evaluated = alerts_created = suppressed = failed = skipped = 0
            for rule_id in rule_ids:
                try:
                    result = await self._evaluate(rule_id, None)
                except SoftTimeLimitExceeded:
                    # The worker is being stopped; swallowing this would
                    # keep evaluating past the soft limit and lose the
                    # remaining rules silently. Unevaluated rules keep
                    # their old last_evaluated_at, so the next run's
                    # ordering reaches them first.
                    await self._uow.rollback()
                    raise
                except (NotFoundError, InvalidStateError):
                    # Deleted, deactivated, or edited between listing and
                    # evaluating is a normal race, not a failed run.
                    await self._uow.rollback()
                    skipped += 1
                    continue
                except Exception:
                    # One rule's provider or data failure is isolated:
                    # counted, logged, and the run moves on.
                    await self._uow.rollback()
                    failed += 1
                    logger.exception(
                        "monitoring_rule_evaluation_failed",
                        extra={
                            "event": "monitoring_rule_evaluation_failed",
                            "rule_id": str(rule_id),
                        },
                    )
                    continue
                evaluated += 1
                if result.alert_created:
                    alerts_created += 1
                elif result.suppressed_reason is not SuppressedReason.NONE:
                    suppressed += 1
            counts = ScheduledEvaluationCounts(
                evaluated=evaluated,
                alerts_created=alerts_created,
                suppressed=suppressed,
                failed=failed,
                skipped=skipped,
            )
            logger.info(
                "monitoring_rules_evaluated",
                extra={"event": "monitoring_rules_evaluated", **counts.as_dict()},
            )
            return counts
        finally:
            await self._monitoring.release_scheduled_lock()

    async def list_alerts(
        self,
        owner_id: uuid.UUID,
        pagination: PaginationParams,
        sort: str,
        *,
        is_read: bool | None = None,
        rule_id: uuid.UUID | None = None,
    ) -> tuple[list[AlertResult], int]:
        _validate_sort(sort, ALERT_SORT_FIELDS)
        rows, total = await self._monitoring.list_alerts_for_owner(
            owner_id,
            pagination.offset,
            pagination.limit,
            sort,
            is_read=is_read,
            rule_id=rule_id,
        )
        return [
            _alert_result(alert, rule_name, area_name) for alert, rule_name, area_name in rows
        ], total

    async def unread_count(self, owner_id: uuid.UUID) -> int:
        return await self._monitoring.count_unread_alerts(owner_id)

    async def mark_alert_read(self, owner_id: uuid.UUID, alert_id: uuid.UUID) -> AlertResult:
        row = await self._monitoring.get_alert_for_owner(alert_id, owner_id)
        if row is None:
            raise NotFoundError("Alert was not found.")
        alert, rule_name, area_name = row
        if not alert.is_read:
            alert.is_read = True
            alert.read_at = self._now()
            try:
                alert = await self._monitoring.update_alert(alert)
                await self._uow.commit()
            except StaleDataError as error:
                await self._uow.rollback()
                raise NotFoundError("Alert was not found.") from error
        return _alert_result(alert, rule_name, area_name)

    async def mark_all_alerts_read(self, owner_id: uuid.UUID) -> int:
        updated = await self._monitoring.mark_all_alerts_read(owner_id, self._now())
        await self._uow.commit()
        return updated

    async def _create_alert(self, alert: Alert) -> Alert | None:
        try:
            return await self._monitoring.create_alert(alert)
        except IntegrityError as error:
            await self._uow.rollback()
            if _is_area_or_rule_fk(error):
                raise NotFoundError("Monitoring rule was not found.") from error
            raise

    async def _get_owned_rule(
        self, owner_id: uuid.UUID, rule_id: uuid.UUID
    ) -> tuple[MonitoringRule, Any]:
        row = await self._monitoring.get_rule_for_owner(rule_id, owner_id)
        if row is None:
            raise NotFoundError("Monitoring rule was not found.")
        return row

    def _now(self) -> datetime:
        now = self._clock()
        return now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)

    async def _evaluate(self, rule_id: uuid.UUID, owner_id: uuid.UUID | None) -> EvaluationResult:
        row = (
            await self._monitoring.get_rule_for_owner(rule_id, owner_id)
            if owner_id is not None
            else await self._monitoring.get_rule(rule_id)
        )
        if row is None:
            raise NotFoundError("Monitoring rule was not found.")
        rule, area = row
        if not rule.is_active:
            raise InvalidStateError("Monitoring rule is inactive and cannot be evaluated.")

        now = self._now()
        data_mode = DataMode(rule.data_mode)
        window_end = now.date()
        if data_mode is not DataMode.SYNTHETIC:
            # Archive data is published with a lag; evaluating inside it would
            # present incomplete real data as a finished window.
            window_end -= timedelta(days=self._config.archive_lag_days)
        window_start = window_end - timedelta(days=rule.window_days - 1)

        stored_geometry = _geometry_dict(area)
        area_name = area.name
        # Everything the observed value and alert snapshot depend on,
        # including the area geometry and name the message quotes. The
        # final persist re-checks all of it under row locks.
        snapshot = (
            rule.owner_id,
            rule.area_id,
            rule.metric,
            rule.operator,
            rule.threshold_celsius,
            rule.window_days,
            rule.data_mode,
            rule.resolution_meters,
            rule.cooldown_minutes,
            stored_geometry,
            area_name,
        )
        # The provider call can take seconds with retries; it must not hold a
        # pooled database connection while it runs.
        await self._uow.release()

        validated = validate_polygon(
            stored_geometry, self._config.max_vertices, self._config.max_area_km2
        )
        grid = generate_grid(
            validated.polygon,
            snapshot[7],
            min_resolution_meters=self._config.min_resolution_meters,
            max_resolution_meters=self._config.max_resolution_meters,
            max_cells=self._config.max_grid_cells,
        )
        provider = self._provider_factory(data_mode)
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
                start_date=window_start,
                end_date=window_end,
            )
        )
        by_index = {temperature.cell_index: temperature for temperature in temperatures}
        if set(by_index) != {cell.index for cell in grid} or len(temperatures) != len(grid):
            raise ProviderUnavailableError(
                "Weather provider returned an incomplete set of cells.", retryable=False
            )
        provenance = temperatures[0].provenance
        observation_count = temperatures[0].summary.observation_count
        if (
            any(temperature.provenance != provenance for temperature in temperatures)
            or any(
                temperature.summary.observation_count != observation_count
                for temperature in temperatures
            )
            or provenance.data_mode is not data_mode
            or provenance.start_date != window_start
            or provenance.end_date != window_end
        ):
            raise ProviderUnavailableError(
                "Weather provider returned inconsistent provenance.", retryable=False
            )

        metric = MonitoringMetric(snapshot[2])
        if metric is MonitoringMetric.MEAN_TEMPERATURE:
            total_area = sum(cell.area_km2 for cell in grid)
            observed = round(
                sum(by_index[cell.index].summary.mean_celsius * cell.area_km2 for cell in grid)
                / total_area,
                4,
            )
        elif metric is MonitoringMetric.MAX_TEMPERATURE:
            observed = round(max(item.summary.max_celsius for item in temperatures), 4)
        else:
            observed = round(min(item.summary.min_celsius for item in temperatures), 4)
        operator = ComparisonOperator(snapshot[3])
        threshold = snapshot[4]
        condition_met = _condition_met(operator, observed, threshold)
        stored_provenance = provenance_payload(provenance, snapshot[7], observation_count)

        # Re-read under row locks: a concurrent edit, pause, delete, or
        # area change either committed before this read (and is compared
        # against the snapshot) or waits until this persist commits.
        row = await self._monitoring.get_rule_for_update(rule_id, owner_id)
        if row is None:
            await self._uow.rollback()
            raise NotFoundError("Monitoring rule was not found.")
        rule, area = row
        current = (
            rule.owner_id,
            rule.area_id,
            rule.metric,
            rule.operator,
            rule.threshold_celsius,
            rule.window_days,
            rule.data_mode,
            rule.resolution_meters,
            rule.cooldown_minutes,
            _geometry_dict(area),
            area.name,
        )
        if not rule.is_active or current != snapshot:
            await self._uow.rollback()
            raise InvalidStateError("Monitoring rule changed during evaluation; evaluate it again.")
        # Cooldown is decided from the fresh last-* state under the lock,
        # not the pre-provider snapshot: a concurrent evaluation that
        # alerted or cleared in between must count.
        previous_condition_met = rule.last_condition_met
        previous_window = (rule.last_window_start, rule.last_window_end)
        last_alert_at = rule.last_alert_at
        # Completion time, not start time: the provider call can take
        # seconds, and cooldown/last-evaluated ordering measure from when
        # the evaluation actually finished.
        completed_at = self._now()

        alert_created = False
        alert_id: uuid.UUID | None = None
        suppressed_reason = SuppressedReason.NONE
        if not condition_met:
            suppressed_reason = SuppressedReason.CONDITION_NOT_MET
        else:
            existing = await self._monitoring.get_alert_by_identity(
                rule.id,
                rule.area_id,
                window_start,
                window_end,
                rule.metric,
                rule.operator,
                threshold,
                rule.data_mode,
                rule.resolution_meters,
            )
            if existing is not None:
                suppressed_reason = SuppressedReason.DUPLICATE_WINDOW
                alert_id = existing.id
            elif (
                previous_condition_met is True
                and last_alert_at is not None
                and previous_window != (window_start, window_end)
                and completed_at < last_alert_at + timedelta(minutes=rule.cooldown_minutes)
            ):
                suppressed_reason = SuppressedReason.COOLDOWN
            else:
                synthetic_note = (
                    " Includes synthetic variation." if provenance.contains_synthetic else ""
                )
                alert = await self._create_alert(
                    Alert(
                        id=uuid.uuid4(),
                        owner_id=rule.owner_id,
                        rule_id=rule.id,
                        area_id=rule.area_id,
                        metric=rule.metric,
                        operator=rule.operator,
                        threshold_celsius=threshold,
                        observed_value_celsius=observed,
                        window_start=window_start,
                        window_end=window_end,
                        data_mode=rule.data_mode,
                        resolution_meters=rule.resolution_meters,
                        contains_synthetic=provenance.contains_synthetic,
                        provenance=stored_provenance,
                        message=(
                            f"{_METRIC_LABELS[metric]} for {area_name} was {observed:.1f} C "
                            f"from {window_start.isoformat()} to {window_end.isoformat()}, "
                            f"{_OPERATOR_LABELS[operator]} the {threshold:.1f} C threshold "
                            f"({rule.data_mode} data).{synthetic_note}"
                        ),
                        is_read=False,
                    )
                )
                if alert is None:
                    existing = await self._monitoring.get_alert_by_identity(
                        rule.id,
                        rule.area_id,
                        window_start,
                        window_end,
                        rule.metric,
                        rule.operator,
                        threshold,
                        rule.data_mode,
                        rule.resolution_meters,
                    )
                    suppressed_reason = SuppressedReason.DUPLICATE_WINDOW
                    alert_id = existing.id if existing is not None else None
                else:
                    alert_created = True
                    alert_id = alert.id
                    rule.last_alert_at = completed_at

        rule.last_evaluated_at = completed_at
        rule.last_observed_value_celsius = observed
        rule.last_window_start = window_start
        rule.last_window_end = window_end
        rule.last_condition_met = condition_met
        try:
            updated = await self._monitoring.update_rule(rule)
            await self._uow.commit()
        except StaleDataError as error:
            await self._uow.rollback()
            raise NotFoundError("Monitoring rule was not found.") from error
        except IntegrityError as error:
            await self._uow.rollback()
            if _is_area_or_rule_fk(error):
                raise NotFoundError("Monitoring rule was not found.") from error
            raise
        logger.info(
            "monitoring_rule_evaluated",
            extra={
                "event": "monitoring_rule_evaluated",
                "rule_id": str(rule.id),
                "owner_id": str(rule.owner_id),
                "condition_met": condition_met,
                "alert_created": alert_created,
                "suppressed_reason": suppressed_reason.value,
            },
        )
        return EvaluationResult(
            rule=_rule_result(updated, area.name),
            window_start=window_start,
            window_end=window_end,
            observed_value_celsius=observed,
            condition_met=condition_met,
            alert_created=alert_created,
            suppressed_reason=suppressed_reason,
            alert_id=alert_id,
            provenance=stored_provenance,
        )
