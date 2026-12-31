import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from geoalchemy2.shape import from_shape
from shapely.geometry import Polygon
from sqlalchemy.exc import IntegrityError

from app.core.errors import (
    InvalidStateError,
    LimitExceededError,
    NotFoundError,
    ProviderUnavailableError,
    ValidationAppError,
)
from app.core.pagination import PaginationParams
from app.integrations.weather.provider import (
    CellTemperature,
    DataMode,
    Provenance,
    TemperatureSummary,
    WeatherRequest,
)
from app.modules.areas.models import Area
from app.modules.monitoring.models import ComparisonOperator, MonitoringMetric
from app.modules.monitoring.schemas import SuppressedReason
from app.modules.monitoring.service import (
    MonitoringConfig,
    MonitoringRuleChanges,
    MonitoringService,
)
from tests.unit.fakes import FakeAreaRepository, FakeMonitoringRepository, FakeUnitOfWork


class FakeProvider:
    def __init__(
        self,
        mode: DataMode,
        state: dict[str, float],
        *,
        fail: bool = False,
        soft_limit: bool = False,
        on_fetch: Callable[[], None] | None = None,
    ) -> None:
        self._mode = mode
        self._state = state
        self._fail = fail
        self._soft_limit = soft_limit
        self._on_fetch = on_fetch

    async def fetch_cell_temperatures(self, request: WeatherRequest) -> tuple[CellTemperature, ...]:
        if self._on_fetch is not None:
            self._on_fetch()
        if self._soft_limit:
            raise SoftTimeLimitExceeded()
        if self._fail:
            raise ProviderUnavailableError("provider down")
        summary = TemperatureSummary(
            mean_celsius=self._state["mean"],
            min_celsius=self._state["min"],
            max_celsius=self._state["max"],
            observation_count=(request.end_date - request.start_date).days * 24 + 24,
        )
        provenance = Provenance(
            provider=self._mode.value,
            data_mode=self._mode,
            dataset="test-dataset",
            retrieved_at=datetime(2026, 12, 31, tzinfo=UTC),
            start_date=request.start_date,
            end_date=request.end_date,
            contains_synthetic=self._mode is not DataMode.REAL,
            source_resolution_meters=25000 if self._mode is not DataMode.SYNTHETIC else None,
            synthetic_seed=42 if self._mode is not DataMode.REAL else None,
            synthetic_version=1 if self._mode is not DataMode.REAL else None,
            attribution="Weather data by Open-Meteo.com (CC BY 4.0)"
            if self._mode is not DataMode.SYNTHETIC
            else None,
        )
        return tuple(
            CellTemperature(
                cell_index=cell.index,
                longitude=cell.longitude,
                latitude=cell.latitude,
                summary=summary,
                provenance=provenance,
            )
            for cell in request.cells
        )


class Harness:
    def __init__(self, **config_overrides: object) -> None:
        self.owner = uuid.uuid4()
        self.other = uuid.uuid4()
        self.areas = FakeAreaRepository()
        self.monitoring = FakeMonitoringRepository(self.areas.areas)
        self.state = {"mean": 34.0, "min": 28.0, "max": 38.0}
        self.now = datetime(2026, 12, 31, 12, tzinfo=UTC)
        self.fail_modes: set[DataMode] = set()
        self.soft_limit_modes: set[DataMode] = set()
        self.on_fetch: Callable[[], None] | None = None
        self.service = MonitoringService(
            monitoring=self.monitoring,
            areas=self.areas,
            unit_of_work=FakeUnitOfWork(),
            config=MonitoringConfig(
                **{
                    "max_area_km2": 2500,
                    "max_vertices": 1000,
                    "min_resolution_meters": 100,
                    "max_resolution_meters": 1000,
                    "max_grid_cells": 10000,
                    "archive_lag_days": 6,
                    "default_cooldown_minutes": 360,
                    **config_overrides,
                }  # type: ignore[arg-type]
            ),
            provider_factory=lambda mode: FakeProvider(
                mode,
                self.state,
                fail=mode in self.fail_modes,
                soft_limit=mode in self.soft_limit_modes,
                on_fetch=self.on_fetch,
            ),
            clock=lambda: self.now,
        )

    async def make_area(
        self, owner: uuid.UUID | None = None, name: str = "Ikeja study area"
    ) -> Area:
        polygon = Polygon(
            [(3.385, 6.445), (3.395, 6.445), (3.395, 6.455), (3.385, 6.455), (3.385, 6.445)]
        )
        return await self.areas.create(
            Area(
                id=uuid.uuid4(),
                owner_id=owner or self.owner,
                name=name,
                geometry=from_shape(polygon, srid=4326),
                area_km2=1.22,
            )
        )

    async def make_rule(self, **overrides: object) -> uuid.UUID:
        area = await self.make_area()
        values: dict[str, object] = {
            "name": "Ikeja heat watch",
            "area_id": area.id,
            "metric": MonitoringMetric.MEAN_TEMPERATURE,
            "operator": ComparisonOperator.GT,
            "threshold_celsius": 33.0,
            "window_days": 7,
            "data_mode": DataMode.HYBRID,
            "resolution_meters": 500,
            "cooldown_minutes": None,
            "is_active": True,
        }
        values.update(overrides)
        result = await self.service.create_rule(self.owner, **values)  # type: ignore[arg-type]
        return result.id


async def test_create_defaults_and_owner_scoped_crud() -> None:
    harness = Harness()
    area = await harness.make_area()
    created = await harness.service.create_rule(
        harness.owner,
        name="Ikeja heat watch",
        area_id=area.id,
        metric=MonitoringMetric.MEAN_TEMPERATURE,
        operator=ComparisonOperator.GT,
        threshold_celsius=33.0,
        window_days=7,
        data_mode=DataMode.HYBRID,
        resolution_meters=500,
        cooldown_minutes=None,
        is_active=True,
    )
    assert created.cooldown_minutes == 360
    assert created.area_name == "Ikeja study area"
    assert created.last_evaluated_at is None

    with pytest.raises(NotFoundError):
        await harness.service.get_rule(harness.other, created.id)
    with pytest.raises(NotFoundError):
        await harness.service.update_rule(
            harness.other,
            created.id,
            MonitoringRuleChanges(fields_set=frozenset({"name"}), name="Hijacked"),
        )
    with pytest.raises(NotFoundError):
        await harness.service.delete_rule(harness.other, created.id)

    listed, total = await harness.service.list_rules(
        harness.owner, PaginationParams(), "-createdAt", is_active=True, area_id=area.id
    )
    assert total == 1
    assert listed[0].id == created.id
    listed, total = await harness.service.list_rules(
        harness.other, PaginationParams(), "-createdAt"
    )
    assert (listed, total) == ([], 0)

    await harness.service.delete_rule(harness.owner, created.id)
    with pytest.raises(NotFoundError):
        await harness.service.get_rule(harness.owner, created.id)


async def test_create_rule_on_other_users_area_is_not_found() -> None:
    harness = Harness()
    area = await harness.make_area(owner=harness.other)
    with pytest.raises(NotFoundError):
        await harness.service.create_rule(
            harness.owner,
            name="Nope",
            area_id=area.id,
            metric=MonitoringMetric.MEAN_TEMPERATURE,
            operator=ComparisonOperator.GT,
            threshold_celsius=33.0,
            window_days=7,
            data_mode=DataMode.HYBRID,
            resolution_meters=500,
            cooldown_minutes=None,
            is_active=True,
        )


async def test_material_update_clears_last_evaluation() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()
    await harness.service.evaluate_rule(harness.owner, rule_id)
    updated = await harness.service.update_rule(
        harness.owner,
        rule_id,
        MonitoringRuleChanges(fields_set=frozenset({"threshold_celsius"}), threshold_celsius=35.0),
    )
    assert updated.last_evaluated_at is None
    assert updated.last_condition_met is None
    assert updated.last_alert_at is not None


async def test_breach_creates_labelled_alert_and_dedupes_same_window() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()
    first = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert first.alert_created is True
    assert first.suppressed_reason is SuppressedReason.NONE
    assert first.window_end == date(2026, 12, 25)
    assert first.window_start == date(2026, 12, 19)
    assert first.observed_value_celsius == 34.0
    assert first.provenance["containsSynthetic"] is True
    assert first.rule.last_condition_met is True

    second = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert second.alert_created is False
    assert second.suppressed_reason is SuppressedReason.DUPLICATE_WINDOW
    assert second.alert_id == first.alert_id
    assert len(harness.monitoring.alerts) == 1

    alerts, total = await harness.service.list_alerts(
        harness.owner, PaginationParams(), "-createdAt", is_read=False, rule_id=rule_id
    )
    assert total == 1
    assert alerts[0].contains_synthetic is True
    assert "synthetic" in alerts[0].message


async def test_synthetic_window_ends_today_and_condition_not_met() -> None:
    harness = Harness()
    harness.state["mean"] = 30.0
    rule_id = await harness.make_rule(data_mode=DataMode.SYNTHETIC)
    result = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert result.window_end == date(2026, 12, 31)
    assert result.condition_met is False
    assert result.suppressed_reason is SuppressedReason.CONDITION_NOT_MET
    assert result.alert_id is None


@pytest.mark.parametrize(
    ("metric", "expected"),
    [
        (MonitoringMetric.MEAN_TEMPERATURE, 34.0),
        (MonitoringMetric.MAX_TEMPERATURE, 38.0),
        (MonitoringMetric.MIN_TEMPERATURE, 28.0),
    ],
)
async def test_metric_observed_values(metric: MonitoringMetric, expected: float) -> None:
    harness = Harness()
    rule_id = await harness.make_rule(metric=metric, threshold_celsius=20.0)
    result = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert result.observed_value_celsius == expected


async def test_cooldown_suppresses_continuing_breach() -> None:
    harness = Harness()
    rule_id = await harness.make_rule(cooldown_minutes=10080)
    first = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert first.alert_created is True
    harness.now += timedelta(days=1)
    second = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert second.alert_created is False
    assert second.suppressed_reason is SuppressedReason.COOLDOWN
    assert len(harness.monitoring.alerts) == 1


async def test_clear_then_breach_alerts_inside_cooldown() -> None:
    harness = Harness()
    rule_id = await harness.make_rule(cooldown_minutes=10080)
    await harness.service.evaluate_rule(harness.owner, rule_id)
    harness.now += timedelta(days=1)
    harness.state["mean"] = 30.0
    cleared = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert cleared.condition_met is False
    harness.now += timedelta(days=1)
    harness.state["mean"] = 35.0
    breached = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert breached.alert_created is True
    assert len(harness.monitoring.alerts) == 2


async def test_inactive_rule_manual_409_and_not_scheduled() -> None:
    harness = Harness()
    rule_id = await harness.make_rule(is_active=False)
    with pytest.raises(InvalidStateError):
        await harness.service.evaluate_rule(harness.owner, rule_id)
    counts = await harness.service.evaluate_active_rules()
    assert counts.evaluated == 0
    assert counts.failed == 0


async def test_scheduled_run_isolates_one_rule_failure() -> None:
    harness = Harness()
    await harness.make_rule(data_mode=DataMode.SYNTHETIC)
    await harness.make_rule(data_mode=DataMode.HYBRID)
    harness.fail_modes = {DataMode.SYNTHETIC}
    counts = await harness.service.evaluate_active_rules()
    assert counts.evaluated == 1
    assert counts.alerts_created == 1
    assert counts.failed == 1


async def test_deleted_area_cascades_and_scheduled_run_does_not_error() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()
    await harness.service.evaluate_rule(harness.owner, rule_id)
    rule = harness.monitoring.rules[rule_id]
    del harness.areas.areas[rule.area_id]
    listed, total = await harness.service.list_rules(
        harness.owner, PaginationParams(), "-createdAt"
    )
    assert (listed, total) == ([], 0)
    counts = await harness.service.evaluate_active_rules()
    assert counts.evaluated == 0
    assert counts.failed == 0
    assert await harness.service.unread_count(harness.owner) == 0


async def test_mark_read_owner_only_idempotent_and_mark_all() -> None:
    harness = Harness()
    rule_id = await harness.make_rule(cooldown_minutes=0)
    await harness.service.evaluate_rule(harness.owner, rule_id)
    harness.now += timedelta(days=1)
    await harness.service.evaluate_rule(harness.owner, rule_id)
    assert await harness.service.unread_count(harness.owner) == 2
    alerts, _total = await harness.service.list_alerts(
        harness.owner, PaginationParams(), "createdAt"
    )
    with pytest.raises(NotFoundError):
        await harness.service.mark_alert_read(harness.other, alerts[0].id)
    read = await harness.service.mark_alert_read(harness.owner, alerts[0].id)
    assert read.is_read is True
    assert read.read_at is not None
    again = await harness.service.mark_alert_read(harness.owner, alerts[0].id)
    assert again.read_at == read.read_at
    assert await harness.service.mark_all_alerts_read(harness.owner) == 1
    assert await harness.service.mark_all_alerts_read(harness.owner) == 0
    assert await harness.service.unread_count(harness.owner) == 0


async def test_active_rule_cap_on_create_and_activate() -> None:
    harness = Harness(max_active_rules_per_user=2)
    await harness.make_rule()
    await harness.make_rule()
    with pytest.raises(LimitExceededError, match="limit is 2"):
        await harness.make_rule()
    inactive_id = await harness.make_rule(is_active=False)
    with pytest.raises(LimitExceededError, match="Pause or delete"):
        await harness.service.update_rule(
            harness.owner,
            inactive_id,
            MonitoringRuleChanges(fields_set=frozenset({"is_active"}), is_active=True),
        )
    rules, _total = await harness.service.list_rules(
        harness.owner, PaginationParams(), "-createdAt", is_active=True
    )
    await harness.service.update_rule(
        harness.owner,
        rules[0].id,
        MonitoringRuleChanges(fields_set=frozenset({"is_active"}), is_active=False),
    )
    activated = await harness.service.update_rule(
        harness.owner,
        inactive_id,
        MonitoringRuleChanges(fields_set=frozenset({"is_active"}), is_active=True),
    )
    assert activated.is_active is True


async def test_scheduled_ordering_nulls_first_and_batch_cap() -> None:
    harness = Harness(evaluation_batch_size=2)
    first = await harness.make_rule()
    second = await harness.make_rule()
    third = await harness.make_rule()
    harness.monitoring.rules[first].last_evaluated_at = harness.now
    harness.monitoring.rules[second].last_evaluated_at = harness.now - timedelta(hours=1)
    assert await harness.monitoring.list_active_rule_ids(2) == [third, second]
    counts = await harness.service.evaluate_active_rules()
    assert counts.evaluated == 2
    assert harness.monitoring.rules[first].last_evaluated_at == harness.now
    counts = await harness.service.evaluate_active_rules()
    assert counts.evaluated == 2
    assert harness.monitoring.scheduled_lock_held is False


async def test_scheduled_overlap_is_skipped_whole() -> None:
    harness = Harness()
    await harness.make_rule()
    harness.monitoring.scheduled_lock_available = False
    counts = await harness.service.evaluate_active_rules()
    assert counts.evaluated == 0
    assert counts.skipped == 1
    assert counts.failed == 0


async def test_scheduled_soft_time_limit_is_reraised_and_lock_released() -> None:
    harness = Harness()
    await harness.make_rule(data_mode=DataMode.SYNTHETIC)
    harness.soft_limit_modes = {DataMode.SYNTHETIC}
    with pytest.raises(SoftTimeLimitExceeded):
        await harness.service.evaluate_active_rules()
    assert harness.monitoring.scheduled_lock_held is False


async def test_scheduled_list_failure_propagates_and_lock_released() -> None:
    harness = Harness()

    async def broken_list(limit: int) -> list[uuid.UUID]:
        raise RuntimeError("database down")

    harness.monitoring.list_active_rule_ids = broken_list  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="database down"):
        await harness.service.evaluate_active_rules()
    assert harness.monitoring.scheduled_lock_held is False


async def test_grid_feasibility_rejected_at_create_and_update() -> None:
    harness = Harness(max_grid_cells=8)
    with pytest.raises(ValidationAppError) as raised:
        await harness.make_rule(resolution_meters=500)
    assert raised.value.details is not None
    assert raised.value.details[0].field == "resolutionMeters"

    roomy = Harness()
    rule_id = await roomy.make_rule(resolution_meters=500)
    roomy.service._config = MonitoringConfig(
        max_area_km2=2500,
        max_vertices=1000,
        min_resolution_meters=100,
        max_resolution_meters=1000,
        max_grid_cells=100,
        archive_lag_days=6,
        default_cooldown_minutes=360,
    )
    with pytest.raises(ValidationAppError):
        await roomy.service.update_rule(
            roomy.owner,
            rule_id,
            MonitoringRuleChanges(
                fields_set=frozenset({"resolution_meters"}), resolution_meters=100
            ),
        )
    assert roomy.monitoring.rules[rule_id].resolution_meters == 500

    floored = Harness(min_resolution_meters=600)
    with pytest.raises(ValidationAppError):
        await floored.make_rule(resolution_meters=500)


async def test_dedupe_identity_includes_resolution_and_area() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()
    first = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert first.alert_created is True
    await harness.service.update_rule(
        harness.owner,
        rule_id,
        MonitoringRuleChanges(fields_set=frozenset({"resolution_meters"}), resolution_meters=600),
    )
    second = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert second.alert_created is True
    assert second.alert_id != first.alert_id
    alerts, total = await harness.service.list_alerts(
        harness.owner, PaginationParams(), "createdAt"
    )
    assert total == 2
    assert [alert.resolution_meters for alert in alerts] == [500, 600]

    new_area = await harness.make_area(name="Other study area")
    await harness.service.update_rule(
        harness.owner,
        rule_id,
        MonitoringRuleChanges(fields_set=frozenset({"area_id"}), area_id=new_area.id),
    )
    third = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert third.alert_created is True
    assert len(harness.monitoring.alerts) == 3


async def test_rule_changed_during_evaluation_is_invalid_state() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()
    harness.on_fetch = lambda: setattr(harness.monitoring.rules[rule_id], "threshold_celsius", 40.0)
    with pytest.raises(InvalidStateError, match="changed during evaluation"):
        await harness.service.evaluate_rule(harness.owner, rule_id)
    assert harness.monitoring.alerts == {}
    assert harness.monitoring.rules[rule_id].last_evaluated_at is None


async def test_area_renamed_during_evaluation_is_invalid_state() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()
    area_id = harness.monitoring.rules[rule_id].area_id
    harness.on_fetch = lambda: setattr(harness.areas.areas[area_id], "name", "Renamed")
    with pytest.raises(InvalidStateError, match="changed during evaluation"):
        await harness.service.evaluate_rule(harness.owner, rule_id)


async def test_rule_deleted_during_evaluation_manual_404_scheduled_skipped() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()

    def delete_rule() -> None:
        harness.monitoring.rules.pop(rule_id, None)

    harness.on_fetch = delete_rule
    with pytest.raises(NotFoundError):
        await harness.service.evaluate_rule(harness.owner, rule_id)

    scheduled = Harness()
    scheduled_id = await scheduled.make_rule()

    def delete_scheduled() -> None:
        scheduled.monitoring.rules.pop(scheduled_id, None)

    scheduled.on_fetch = delete_scheduled
    counts = await scheduled.service.evaluate_active_rules()
    assert counts.skipped == 1
    assert counts.failed == 0


async def test_cooldown_decided_from_fresh_state_under_lock() -> None:
    harness = Harness()
    rule_id = await harness.make_rule(cooldown_minutes=10080)
    await harness.service.evaluate_rule(harness.owner, rule_id)
    harness.now += timedelta(days=1)
    # A concurrent evaluation cleared the condition while this one fetched;
    # the fresh last-* state, not the pre-fetch snapshot, decides cooldown.
    harness.on_fetch = lambda: setattr(
        harness.monitoring.rules[rule_id], "last_condition_met", False
    )
    result = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert result.alert_created is True


async def test_last_timestamps_are_completion_times() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()
    started = harness.now

    def advance_clock() -> None:
        harness.now += timedelta(minutes=5)

    harness.on_fetch = advance_clock
    result = await harness.service.evaluate_rule(harness.owner, rule_id)
    assert result.rule.last_evaluated_at == started + timedelta(minutes=5)
    assert result.rule.last_alert_at == started + timedelta(minutes=5)


async def test_area_deleted_race_on_create_and_update_is_404() -> None:
    harness = Harness()
    area = await harness.make_area()
    orig = Exception("fk")
    orig.diag = SimpleNamespace(constraint_name="monitoring_rules_area_id_fkey")  # type: ignore[attr-defined]

    async def broken_create(rule: object) -> object:
        raise IntegrityError("insert", {}, orig)

    harness.monitoring.create_rule = broken_create  # type: ignore[method-assign,assignment]
    with pytest.raises(NotFoundError, match="Area"):
        await harness.service.create_rule(
            harness.owner,
            name="Race watch",
            area_id=area.id,
            metric=MonitoringMetric.MEAN_TEMPERATURE,
            operator=ComparisonOperator.GT,
            threshold_celsius=33.0,
            window_days=7,
            data_mode=DataMode.HYBRID,
            resolution_meters=500,
            cooldown_minutes=None,
            is_active=True,
        )

    other = Harness()
    rule_id = await other.make_rule()
    new_area = await other.make_area(name="New area")

    async def broken_update(rule: object) -> object:
        raise IntegrityError("update", {}, orig)

    other.monitoring.update_rule = broken_update  # type: ignore[method-assign,assignment]
    with pytest.raises(NotFoundError, match="Area"):
        await other.service.update_rule(
            other.owner,
            rule_id,
            MonitoringRuleChanges(fields_set=frozenset({"area_id"}), area_id=new_area.id),
        )


async def test_mark_all_read_bumps_updated_at() -> None:
    harness = Harness()
    rule_id = await harness.make_rule()
    await harness.service.evaluate_rule(harness.owner, rule_id)
    alert = next(iter(harness.monitoring.alerts.values()))
    harness.now += timedelta(hours=2)
    assert await harness.service.mark_all_alerts_read(harness.owner) == 1
    assert alert.read_at == harness.now
    assert alert.updated_at == harness.now
