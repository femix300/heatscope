import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import shape

from app.core.errors import (
    IdempotencyConflictError,
    InvalidDateRangeError,
    InvalidStateError,
    LimitExceededError,
    NotFoundError,
    ProviderUnavailableError,
    ValidationAppError,
)
from app.core.pagination import PaginationParams
from app.geospatial.classification import HeatThresholds
from app.integrations.weather.provider import (
    CellTemperature,
    DataMode,
    Provenance,
    TemperatureSummary,
    WeatherRequest,
)
from app.integrations.weather.synthetic import SyntheticWeatherProvider
from app.modules.analyses.models import Analysis, AnalysisStage, AnalysisStatus
from app.modules.analyses.service import (
    AnalysisConfig,
    AnalysisResult,
    AnalysisService,
    ExecutionOutcome,
    is_retryable,
)
from app.modules.areas.models import Area
from tests.factories import make_polygon
from tests.unit.fakes import FakeAnalysisRepository, FakeAreaRepository, FakeUnitOfWork

FIXED_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
OWNER = uuid.uuid4()
OTHER = uuid.uuid4()


def fixed_clock() -> datetime:
    return FIXED_NOW


class FailingProvider:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls = 0

    async def fetch_cell_temperatures(self, request: WeatherRequest) -> tuple[CellTemperature, ...]:
        self.calls += 1
        raise self.error


class Harness:
    def __init__(
        self,
        provider: object | None = None,
        max_retries: int = 3,
        max_concurrent: int = 3,
        default_mode: DataMode = DataMode.HYBRID,
        thresholds: HeatThresholds | None = None,
    ) -> None:
        self.now = FIXED_NOW
        self.analyses = FakeAnalysisRepository()
        self.areas = FakeAreaRepository()
        self.enqueued: list[uuid.UUID] = []
        self.provider = provider or SyntheticWeatherProvider(seed=42, version=1, clock=fixed_clock)
        self.service = AnalysisService(
            analyses=self.analyses,
            areas=self.areas,
            unit_of_work=FakeUnitOfWork(),
            config=AnalysisConfig(
                max_area_km2=2500,
                max_vertices=1000,
                max_date_range_days=92,
                min_resolution_meters=100,
                max_resolution_meters=1000,
                max_grid_cells=10_000,
                archive_lag_days=6,
                max_retries=max_retries,
                max_concurrent_per_user=max_concurrent,
                default_mode=default_mode,
                thresholds=thresholds or HeatThresholds(30.0, 33.0, 36.0),
            ),
            enqueue=self.enqueued.append,
            provider_factory=lambda mode: self.provider,  # type: ignore[arg-type,return-value]
            clock=lambda: self.now,
        )

    async def add_area(self, owner: uuid.UUID = OWNER) -> Area:
        polygon = shape(make_polygon())
        return await self.areas.create(
            Area(
                id=uuid.uuid4(),
                owner_id=owner,
                name="Ikeja study area",
                geometry=from_shape(polygon, srid=4326),
                area_km2=1.2,
            )
        )

    async def submit(
        self,
        area_id: uuid.UUID,
        *,
        owner: uuid.UUID = OWNER,
        name: str = "Ikeja heat check",
        start: date = date(2026, 12, 1),
        end: date = date(2026, 12, 7),
        resolution: int = 500,
        mode: DataMode | None = DataMode.SYNTHETIC,
        key: str | None = None,
    ) -> tuple[AnalysisResult, bool]:
        return await self.service.submit(
            owner,
            name=name,
            area_id=area_id,
            start_date=start,
            end_date=end,
            resolution_meters=resolution,
            data_mode=mode,
            idempotency_key=key,
        )


async def test_submit_queues_and_enqueues_after_commit() -> None:
    harness = Harness()
    area = await harness.add_area()
    result, created = await harness.submit(area.id)
    assert created is True
    assert result.status == AnalysisStatus.QUEUED
    assert result.stage == "queued"
    assert harness.enqueued == [result.id]


async def test_submit_other_users_area_is_not_found() -> None:
    harness = Harness()
    area = await harness.add_area()
    with pytest.raises(NotFoundError):
        await harness.submit(area.id, owner=OTHER)


async def test_submit_rejects_too_recent_real_dates_naming_latest_available() -> None:
    harness = Harness()
    area = await harness.add_area()
    # Fixed clock is 2026-12-28 with a 6-day lag: latest available 2026-12-22.
    with pytest.raises(InvalidDateRangeError) as raised:
        await harness.submit(area.id, end=date(2026, 12, 23), mode=DataMode.HYBRID)
    assert "2026-12-22" in raised.value.message
    result, _ = await harness.submit(area.id, end=date(2026, 12, 22), mode=DataMode.HYBRID)
    assert result.status == AnalysisStatus.QUEUED
    # Synthetic data has no archive lag.
    await harness.submit(area.id, end=date(2026, 12, 28), mode=DataMode.SYNTHETIC)


async def test_submit_validates_range_and_resolution() -> None:
    harness = Harness()
    area = await harness.add_area()
    with pytest.raises(InvalidDateRangeError):
        await harness.submit(area.id, start=date(2026, 12, 7), end=date(2026, 12, 1))
    with pytest.raises(InvalidDateRangeError):
        await harness.submit(area.id, start=date(2026, 9, 1), end=date(2026, 12, 7))
    with pytest.raises(InvalidDateRangeError):
        await harness.submit(area.id, end=date(2026, 12, 29), mode=DataMode.SYNTHETIC)
    with pytest.raises(ValidationAppError):
        await harness.submit(area.id, resolution=50)


async def test_submit_rejects_oversized_grid_before_enqueue() -> None:
    harness = Harness()
    polygon = shape(make_polygon(half_side_degrees=0.05))
    area = await harness.areas.create(
        Area(
            id=uuid.uuid4(),
            owner_id=OWNER,
            name="Wide area",
            geometry=from_shape(polygon, srid=4326),
            area_km2=120.0,
        )
    )
    with pytest.raises(LimitExceededError):
        await harness.submit(area.id, resolution=100)
    assert harness.enqueued == []


async def test_idempotent_replay_returns_original_without_second_job() -> None:
    harness = Harness()
    area = await harness.add_area()
    first, created_first = await harness.submit(area.id, key="key-1")
    second, created_second = await harness.submit(area.id, key="key-1")
    assert created_first is True
    assert created_second is False
    assert first.id == second.id
    assert len(harness.enqueued) == 1
    assert len(harness.analyses.analyses) == 1


async def test_idempotency_key_with_different_payload_conflicts() -> None:
    harness = Harness()
    area = await harness.add_area()
    await harness.submit(area.id, key="key-1")
    with pytest.raises(IdempotencyConflictError):
        await harness.submit(area.id, key="key-1", resolution=250)


async def test_idempotency_keys_are_scoped_per_user() -> None:
    harness = Harness()
    area = await harness.add_area()
    other_area = await harness.add_area(owner=OTHER)
    first, _ = await harness.submit(area.id, key="shared-key")
    second, created = await harness.submit(other_area.id, owner=OTHER, key="shared-key")
    assert created is True
    assert first.id != second.id


async def test_execute_synthetic_end_to_end_and_duplicate_delivery_is_safe() -> None:
    harness = Harness()
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)

    outcome = await harness.service.execute(submitted.id)
    assert outcome.outcome is ExecutionOutcome.SUCCEEDED

    results = await harness.service.get_results(OWNER, submitted.id)
    assert results.statistics["cellCount"] == len(results.cells) > 0
    assert results.provenance["containsSynthetic"] is True
    assert results.provenance["dataMode"] == "synthetic"
    assert results.provenance["sourceResolutionMeters"] == 500
    assert results.provenance["cacheHit"] is False
    assert sum(results.statistics["bandCounts"].values()) == len(results.cells)
    assert results.statistics["heatThresholds"] == {
        "moderateCelsius": 30.0,
        "highCelsius": 33.0,
        "veryHighCelsius": 36.0,
    }
    for cell in results.cells:
        assert cell.geometry["type"] in {"Polygon", "MultiPolygon"}
        assert cell.min_celsius <= cell.mean_celsius <= cell.max_celsius

    cell_count = len(results.cells)
    duplicate = await harness.service.execute(submitted.id)
    assert duplicate.outcome is ExecutionOutcome.NOT_CLAIMED
    again = await harness.service.get_results(OWNER, submitted.id)
    assert len(again.cells) == cell_count


async def test_results_before_success_and_cross_user_access() -> None:
    harness = Harness()
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    with pytest.raises(InvalidStateError):
        await harness.service.get_results(OWNER, submitted.id)
    with pytest.raises(NotFoundError):
        await harness.service.get_analysis(OTHER, submitted.id)
    with pytest.raises(NotFoundError):
        await harness.service.get_results(OTHER, submitted.id)


async def test_transient_provider_failure_requeues_until_retries_exhausted() -> None:
    provider = FailingProvider(ProviderUnavailableError("down"))
    harness = Harness(provider=provider, max_retries=2)
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id, mode=DataMode.HYBRID, end=date(2026, 12, 7))

    first = await harness.service.execute(submitted.id)
    assert first.outcome is ExecutionOutcome.RETRY_SCHEDULED
    assert first.retry_count == 1
    queued = await harness.service.get_analysis(OWNER, submitted.id)
    assert queued.status == AnalysisStatus.QUEUED
    assert queued.error_code == "PROVIDER_UNAVAILABLE"
    stored = harness.analyses.analyses[submitted.id]
    assert stored.next_attempt_at == FIXED_NOW + timedelta(seconds=30)
    assert stored.attempt_token is None
    # Delivered before its backoff elapses, the retry cannot claim the row.
    early = await harness.service.execute(submitted.id)
    assert early.outcome is ExecutionOutcome.NOT_CLAIMED
    assert provider.calls == 1

    harness.now += timedelta(seconds=31)
    second = await harness.service.execute(submitted.id)
    assert second.outcome is ExecutionOutcome.RETRY_SCHEDULED
    assert stored.next_attempt_at == harness.now + timedelta(seconds=60)
    harness.now += timedelta(seconds=61)
    third = await harness.service.execute(submitted.id)
    assert third.outcome is ExecutionOutcome.FAILED
    failed = await harness.service.get_analysis(OWNER, submitted.id)
    assert failed.status == AnalysisStatus.FAILED
    assert failed.stage == "failed"
    assert failed.retry_count == 2
    assert provider.calls == 3


async def test_non_retryable_provider_data_is_terminal_immediately() -> None:
    provider = FailingProvider(ProviderUnavailableError("incomplete", retryable=False))
    harness = Harness(provider=provider)
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id, mode=DataMode.HYBRID)
    outcome = await harness.service.execute(submitted.id)
    assert outcome.outcome is ExecutionOutcome.FAILED
    assert provider.calls == 1


def test_retry_classification() -> None:
    assert is_retryable(ProviderUnavailableError("down")) is True
    assert is_retryable(ProviderUnavailableError("bad", retryable=False)) is False
    assert is_retryable(InvalidDateRangeError("no")) is False
    assert is_retryable(NotFoundError("no")) is False


async def test_sweeper_reenqueues_stale_queued_and_dead_running() -> None:
    harness = Harness()
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    harness.enqueued.clear()
    stored = harness.analyses.analyses[submitted.id]
    stored.queued_at = FIXED_NOW - timedelta(minutes=10)

    enqueued = await harness.service.sweep_stale(
        queued_cutoff=FIXED_NOW - timedelta(minutes=2),
        running_cutoff=FIXED_NOW - timedelta(minutes=10),
    )
    assert enqueued == 1
    assert harness.enqueued == [submitted.id]
    # Claiming bumped queued_at, so an immediate second sweep is a no-op.
    assert stored.queued_at == FIXED_NOW
    harness.enqueued.clear()
    assert (
        await harness.service.sweep_stale(
            queued_cutoff=FIXED_NOW - timedelta(minutes=2),
            running_cutoff=FIXED_NOW - timedelta(minutes=10),
        )
        == 0
    )

    # Simulate a worker that claimed then died: old heartbeat resets to queued.
    await harness.analyses.claim(submitted.id, FIXED_NOW - timedelta(minutes=30), uuid.uuid4())
    harness.enqueued.clear()
    enqueued = await harness.service.sweep_stale(
        queued_cutoff=FIXED_NOW - timedelta(minutes=2),
        running_cutoff=FIXED_NOW - timedelta(minutes=10),
    )
    assert enqueued == 1
    assert stored.status == AnalysisStatus.QUEUED
    assert stored.retry_count == 1
    assert stored.attempt_token is None
    assert stored.next_attempt_at is None


async def test_execute_unknown_analysis_is_not_claimed() -> None:
    harness = Harness()
    outcome = await harness.service.execute(uuid.uuid4())
    assert outcome.outcome is ExecutionOutcome.NOT_CLAIMED


def test_provenance_payload_shape() -> None:
    from app.integrations.weather.provider import provenance_payload

    payload = provenance_payload(
        Provenance(
            provider="hybrid",
            data_mode=DataMode.HYBRID,
            dataset="era5 + synthetic",
            retrieved_at=FIXED_NOW,
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 7),
            contains_synthetic=True,
            source_resolution_meters=25_000,
            synthetic_seed=42,
            synthetic_version=1,
            attribution="Weather data by Open-Meteo.com (CC BY 4.0)",
            cache_hit=True,
        ),
        resolution_meters=500,
        observation_count=168,
    )
    assert payload["observationCount"] == 168
    assert payload["sourceResolutionMeters"] == 25_000
    assert payload["cacheHit"] is True
    assert payload["retrievedAt"] == "2026-12-28T12:00:00Z"
    summary = TemperatureSummary(30.0, 25.0, 35.0, 168)
    assert summary.observation_count == 168


async def test_concurrent_quota_blocks_new_but_not_replay_or_other_users() -> None:
    harness = Harness(max_concurrent=2)
    area = await harness.add_area()
    first, _ = await harness.submit(area.id, key="quota-key")
    await harness.submit(area.id)
    with pytest.raises(LimitExceededError) as raised:
        await harness.submit(area.id)
    assert raised.value.http_status == 409
    assert "limit is 2" in raised.value.message
    # An idempotent replay is not new work and bypasses the cap.
    replay, created = await harness.submit(area.id, key="quota-key")
    assert created is False
    assert replay.id == first.id
    # The cap is per user.
    other_area = await harness.add_area(owner=OTHER)
    await harness.submit(other_area.id, owner=OTHER)
    # Once one finishes, a slot frees up.
    outcome = await harness.service.execute(first.id)
    assert outcome.outcome is ExecutionOutcome.SUCCEEDED
    await harness.submit(area.id)


async def test_replay_survives_default_mode_change_and_aged_dates() -> None:
    harness = Harness(default_mode=DataMode.HYBRID)
    area = await harness.add_area()
    first, _ = await harness.submit(area.id, mode=None, key="replay-key")
    assert first.data_mode == "hybrid"

    # Same repositories, but the configured default is now synthetic and the
    # clock sits inside the archive lag for the original end date: a fresh
    # submission would resolve a different mode and fail validation, while
    # the replay must still return the original.
    from dataclasses import replace

    changed = AnalysisService(
        analyses=harness.analyses,
        areas=harness.areas,
        unit_of_work=FakeUnitOfWork(),
        config=replace(harness.service._config, default_mode=DataMode.SYNTHETIC),
        enqueue=harness.enqueued.append,
        provider_factory=lambda mode: harness.provider,  # type: ignore[arg-type,return-value]
        clock=lambda: datetime(2026, 12, 10, 12, 0, tzinfo=UTC),
    )
    replay, created = await changed.submit(
        OWNER,
        name="Ikeja heat check",
        area_id=area.id,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 7),
        resolution_meters=500,
        data_mode=None,
        idempotency_key="replay-key",
    )
    assert created is False
    assert replay.id == first.id
    assert replay.data_mode == "hybrid"


async def test_submit_rejects_dates_before_1940_in_every_mode() -> None:
    harness = Harness()
    area = await harness.add_area()
    for mode in (DataMode.SYNTHETIC, DataMode.REAL, DataMode.HYBRID):
        with pytest.raises(InvalidDateRangeError) as raised:
            await harness.submit(area.id, start=date(1939, 12, 31), end=date(1940, 1, 5), mode=mode)
        assert "1940-01-01" in raised.value.message
    result, created = await harness.submit(
        area.id, start=date(1940, 1, 1), end=date(1940, 1, 7), mode=DataMode.SYNTHETIC
    )
    assert created is True
    assert result.start_date == date(1940, 1, 1)


async def test_statistics_mean_is_area_weighted() -> None:
    harness = Harness()
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    await harness.service.execute(submitted.id)
    results = await harness.service.get_results(OWNER, submitted.id)
    areas = [cell.area_km2 for cell in results.cells]
    # Clipped edge cells make the areas unequal, which is what makes the
    # weighting observable rather than a coincidence of equal cells.
    assert len(set(areas)) > 1
    weighted = round(
        sum(cell.mean_celsius * cell.area_km2 for cell in results.cells) / sum(areas), 4
    )
    simple = round(sum(cell.mean_celsius for cell in results.cells) / len(results.cells), 4)
    assert results.statistics["meanCelsius"] == weighted
    assert weighted != simple
    assert results.provenance["observationCount"] == 168


async def test_statistics_record_the_thresholds_used_for_classification() -> None:
    # Tuned thresholds must be persisted with the result, not re-derived
    # from whatever is configured when the results are read back.
    harness = Harness(thresholds=HeatThresholds(28.5, 31.25, 34.0))
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    await harness.service.execute(submitted.id)
    results = await harness.service.get_results(OWNER, submitted.id)
    assert results.statistics["heatThresholds"] == {
        "moderateCelsius": 28.5,
        "highCelsius": 31.25,
        "veryHighCelsius": 34.0,
    }
    for cell in results.cells:
        if cell.mean_celsius < 28.5:
            assert cell.heat_band == "low"
        elif cell.mean_celsius < 31.25:
            assert cell.heat_band == "moderate"
        elif cell.mean_celsius < 34.0:
            assert cell.heat_band == "high"
        else:
            assert cell.heat_band == "very_high"


async def test_fencing_token_blocks_transitions_from_a_stolen_attempt() -> None:
    harness = Harness()
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    token = uuid.uuid4()
    assert await harness.analyses.claim(submitted.id, FIXED_NOW, token) is True
    wrong = uuid.uuid4()
    from app.modules.analyses.models import AnalysisStage

    assert (
        await harness.analyses.set_stage(submitted.id, AnalysisStage.FETCHING, FIXED_NOW, wrong)
        is False
    )
    assert await harness.analyses.fail(submitted.id, "X", "x", FIXED_NOW, wrong) is False
    assert (
        await harness.analyses.requeue_for_retry(
            submitted.id, "X", "x", FIXED_NOW, FIXED_NOW, wrong
        )
        is None
    )
    assert await harness.analyses.complete(submitted.id, [], {}, {}, FIXED_NOW, wrong) is False
    stored = harness.analyses.analyses[submitted.id]
    assert stored.status == AnalysisStatus.RUNNING
    assert stored.error_code is None
    assert harness.analyses.cells.get(submitted.id) in (None, [])


async def test_attempt_that_loses_its_claim_does_not_fail_the_row() -> None:
    class StealingProvider:
        def __init__(self, harness: Harness) -> None:
            self.harness = harness
            self.analysis_id: uuid.UUID | None = None
            self.inner = SyntheticWeatherProvider(seed=42, version=1, clock=fixed_clock)

        async def fetch_cell_temperatures(
            self, request: WeatherRequest
        ) -> tuple[CellTemperature, ...]:
            assert self.analysis_id is not None
            stored = self.harness.analyses.analyses[self.analysis_id]
            # The sweeper reset the row and a newer attempt claimed it.
            stored.attempt_token = uuid.uuid4()
            return await self.inner.fetch_cell_temperatures(request)

    harness = Harness()
    provider = StealingProvider(harness)
    harness.provider = provider
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    provider.analysis_id = submitted.id
    outcome = await harness.service.execute(submitted.id)
    assert outcome.outcome is ExecutionOutcome.NOT_CLAIMED
    stored = harness.analyses.analyses[submitted.id]
    assert stored.status == AnalysisStatus.RUNNING
    assert stored.error_code is None


async def test_inconsistent_provenance_fails_terminally() -> None:
    from dataclasses import replace

    class MixedProvenanceProvider:
        def __init__(self) -> None:
            self.inner = SyntheticWeatherProvider(seed=42, version=1, clock=fixed_clock)

        async def fetch_cell_temperatures(
            self, request: WeatherRequest
        ) -> tuple[CellTemperature, ...]:
            temperatures = await self.inner.fetch_cell_temperatures(request)
            first, *rest = temperatures
            shifted = replace(
                first,
                provenance=replace(first.provenance, retrieved_at=FIXED_NOW + timedelta(hours=1)),
            )
            return (shifted, *rest)

    harness = Harness(provider=MixedProvenanceProvider())
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    outcome = await harness.service.execute(submitted.id)
    assert outcome.outcome is ExecutionOutcome.FAILED
    failed = await harness.service.get_analysis(OWNER, submitted.id)
    assert failed.error_code == "PROVIDER_UNAVAILABLE"
    assert failed.retry_count == 0


async def test_worker_uses_submission_snapshot_not_edited_area() -> None:
    harness = Harness()
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    stored = harness.analyses.analyses[submitted.id]
    assert stored.area_geometry is not None
    assert stored.queued_at == FIXED_NOW
    # Editing the area after submission must not move the analysis.
    shifted = shape(make_polygon(centre_longitude=3.49, centre_latitude=6.55))
    area.geometry = from_shape(shifted, srid=4326)
    outcome = await harness.service.execute(submitted.id)
    assert outcome.outcome is ExecutionOutcome.SUCCEEDED
    results = await harness.service.get_results(OWNER, submitted.id)
    for cell in results.cells:
        assert 3.385 <= cell.center_longitude <= 3.395
        assert 6.445 <= cell.center_latitude <= 6.455


async def test_soft_time_limit_and_database_loss_retry() -> None:
    from celery.exceptions import SoftTimeLimitExceeded
    from sqlalchemy.exc import OperationalError

    for error in (
        SoftTimeLimitExceeded(),
        OperationalError("SELECT 1", {}, Exception("connection lost")),
    ):
        harness = Harness(provider=FailingProvider(error), max_retries=1)
        area = await harness.add_area()
        submitted, _ = await harness.submit(area.id)
        first = await harness.service.execute(submitted.id)
        assert first.outcome is ExecutionOutcome.RETRY_SCHEDULED
        harness.now += timedelta(seconds=31)
        second = await harness.service.execute(submitted.id)
        assert second.outcome is ExecutionOutcome.FAILED


async def test_sweeper_fails_poison_job_instead_of_resetting_forever() -> None:
    harness = Harness(max_retries=2)
    area = await harness.add_area()
    submitted, _ = await harness.submit(area.id)
    stored = harness.analyses.analyses[submitted.id]
    stored.retry_count = 2
    await harness.analyses.claim(submitted.id, FIXED_NOW - timedelta(minutes=30), uuid.uuid4())
    harness.enqueued.clear()
    enqueued = await harness.service.sweep_stale(
        queued_cutoff=FIXED_NOW - timedelta(minutes=2),
        running_cutoff=FIXED_NOW - timedelta(minutes=10),
    )
    assert enqueued == 0
    assert stored.status == AnalysisStatus.FAILED
    assert stored.error_code == "INTERNAL_ERROR"
    assert stored.error_message == "Analysis worker was lost repeatedly."
    assert stored.attempt_token is None


def seed_analysis(
    harness: Harness,
    *,
    analysis_id: int,
    owner: uuid.UUID = OWNER,
    area_id: uuid.UUID,
    name: str,
    status: AnalysisStatus,
    created_at: datetime,
) -> uuid.UUID:
    stage = {
        AnalysisStatus.QUEUED: AnalysisStage.QUEUED,
        AnalysisStatus.RUNNING: AnalysisStage.FETCHING,
        AnalysisStatus.SUCCEEDED: AnalysisStage.COMPLETED,
        AnalysisStatus.FAILED: AnalysisStage.FAILED,
    }[status]
    analysis = Analysis(
        id=uuid.UUID(int=analysis_id),
        owner_id=owner,
        area_id=area_id,
        name=name,
        status=status,
        stage=stage,
        data_mode=DataMode.SYNTHETIC,
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 7),
        resolution_meters=500,
        retry_count=0,
        queued_at=created_at,
        created_at=created_at,
        updated_at=created_at,
    )
    harness.analyses.analyses[analysis.id] = analysis
    return analysis.id


def seed_analysis_history(harness: Harness) -> tuple[uuid.UUID, uuid.UUID, list[uuid.UUID]]:
    # Bravo/Alpha/Alpha with the Alphas tied on created_at, name, and
    # status, so every sort exercises the id tie-break.
    first_area, second_area = uuid.uuid4(), uuid.uuid4()
    earlier = FIXED_NOW - timedelta(days=1)
    ids = [
        seed_analysis(
            harness,
            analysis_id=1,
            area_id=first_area,
            name="Bravo",
            status=AnalysisStatus.SUCCEEDED,
            created_at=FIXED_NOW,
        ),
        seed_analysis(
            harness,
            analysis_id=2,
            area_id=first_area,
            name="Alpha",
            status=AnalysisStatus.QUEUED,
            created_at=earlier,
        ),
        seed_analysis(
            harness,
            analysis_id=3,
            area_id=second_area,
            name="Alpha",
            status=AnalysisStatus.QUEUED,
            created_at=earlier,
        ),
    ]
    seed_analysis(
        harness,
        analysis_id=99,
        owner=OTHER,
        area_id=first_area,
        name="Alpha",
        status=AnalysisStatus.QUEUED,
        created_at=FIXED_NOW,
    )
    return first_area, second_area, ids


async def test_list_analyses_only_returns_own_and_empty_history_is_empty() -> None:
    harness = Harness()
    seed_analysis_history(harness)

    results, total = await harness.service.list_analyses(OWNER, PaginationParams(), "-createdAt")
    assert total == 3
    assert {result.id for result in results} == {uuid.UUID(int=n) for n in (1, 2, 3)}
    assert all(result.data_mode == DataMode.SYNTHETIC for result in results)

    empty, empty_total = await harness.service.list_analyses(
        uuid.uuid4(), PaginationParams(), "-createdAt"
    )
    assert empty == []
    assert empty_total == 0


async def test_list_analyses_filters_by_status_and_area() -> None:
    harness = Harness()
    first_area, second_area, ids = seed_analysis_history(harness)
    bravo, alpha_first, alpha_second = ids

    queued, total = await harness.service.list_analyses(
        OWNER, PaginationParams(), "createdAt", status=AnalysisStatus.QUEUED
    )
    assert [result.id for result in queued] == [alpha_first, alpha_second]
    assert total == 2

    in_first_area, total = await harness.service.list_analyses(
        OWNER, PaginationParams(), "createdAt", area_id=first_area
    )
    assert [result.id for result in in_first_area] == [alpha_first, bravo]
    assert total == 2

    combined, total = await harness.service.list_analyses(
        OWNER,
        PaginationParams(),
        "createdAt",
        status=AnalysisStatus.QUEUED,
        area_id=second_area,
    )
    assert [result.id for result in combined] == [alpha_second]
    assert total == 1

    # A filter matching nothing is an empty page, not an error; that
    # includes an area the caller does not own.
    unmatched, total = await harness.service.list_analyses(
        OWNER, PaginationParams(), "-createdAt", status=AnalysisStatus.RUNNING
    )
    assert unmatched == []
    assert total == 0
    foreign, total = await harness.service.list_analyses(
        OTHER, PaginationParams(), "-createdAt", area_id=second_area
    )
    assert foreign == []
    assert total == 0


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("createdAt", [2, 3, 1]),
        ("-createdAt", [1, 3, 2]),
        ("name", [2, 3, 1]),
        ("-name", [1, 3, 2]),
        ("status", [2, 3, 1]),
        ("-status", [1, 3, 2]),
    ],
)
async def test_list_analyses_sorts_with_id_tiebreak(sort: str, expected: list[int]) -> None:
    harness = Harness()
    seed_analysis_history(harness)

    results, total = await harness.service.list_analyses(OWNER, PaginationParams(), sort)

    assert [result.id for result in results] == [uuid.UUID(int=n) for n in expected]
    assert total == 3


async def test_list_analyses_paginates_with_stable_total() -> None:
    harness = Harness()
    seed_analysis_history(harness)

    first_page, total = await harness.service.list_analyses(
        OWNER, PaginationParams(page=1, limit=2), "name"
    )
    second_page, second_total = await harness.service.list_analyses(
        OWNER, PaginationParams(page=2, limit=2), "name"
    )
    beyond, beyond_total = await harness.service.list_analyses(
        OWNER, PaginationParams(page=3, limit=2), "name"
    )

    assert [result.id for result in first_page] == [uuid.UUID(int=2), uuid.UUID(int=3)]
    assert [result.id for result in second_page] == [uuid.UUID(int=1)]
    assert beyond == []
    assert total == second_total == beyond_total == 3


@pytest.mark.parametrize("sort", ["dataMode", "created_at", ""])
async def test_list_analyses_rejects_sort_outside_whitelist(sort: str) -> None:
    harness = Harness()
    seed_analysis_history(harness)

    with pytest.raises(ValidationAppError) as raised:
        await harness.service.list_analyses(OWNER, PaginationParams(), sort)

    assert raised.value.details is not None
    assert [detail.field for detail in raised.value.details] == ["sort"]
