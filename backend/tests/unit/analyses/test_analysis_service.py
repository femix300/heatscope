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
from app.geospatial.classification import HeatThresholds
from app.integrations.weather.provider import (
    CellTemperature,
    DataMode,
    Provenance,
    TemperatureSummary,
    WeatherRequest,
)
from app.integrations.weather.synthetic import SyntheticWeatherProvider
from app.modules.analyses.models import AnalysisStatus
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
                thresholds=HeatThresholds(30.0, 33.0, 36.0),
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
    from app.modules.analyses.service import _provenance_payload

    payload = _provenance_payload(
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
