import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import get_settings
from app.db.session import create_engine, create_session_factory
from app.modules.analyses.dependencies import build_analysis_service
from app.modules.analyses.service import ExecutionOutcome, ExecutionResult
from app.modules.monitoring.dependencies import build_monitoring_service
from app.workers.celery_app import celery_app


def _enqueue(analysis_id: uuid.UUID) -> None:
    celery_app.send_task("analyses.run", args=[str(analysis_id)])


async def _execute(analysis_id: uuid.UUID) -> ExecutionResult:
    settings = get_settings()
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            service = build_analysis_service(session, settings, _enqueue)
            try:
                return await service.execute(analysis_id)
            finally:
                await service.aclose()
    finally:
        await engine.dispose()


async def _sweep() -> int:
    settings = get_settings()
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    now = datetime.now(UTC)
    try:
        async with session_factory() as session:
            service = build_analysis_service(session, settings, _enqueue)
            try:
                return await service.sweep_stale(
                    queued_cutoff=now - timedelta(minutes=2),
                    # Past the soft time limit the worker has been stopped,
                    # so a running row this old is a dead worker, not slow.
                    running_cutoff=now
                    - timedelta(seconds=settings.celery_task_soft_time_limit_seconds + 60),
                )
            finally:
                await service.aclose()
    finally:
        await engine.dispose()


@celery_app.task(name="analyses.run", bind=True)  # type: ignore[untyped-decorator]
def run_analysis(self: Any, analysis_id: str) -> str:
    """Thin wrapper: the service owns the pipeline and the state machine."""
    result = asyncio.run(_execute(uuid.UUID(analysis_id)))
    if result.outcome is ExecutionOutcome.RETRY_SCHEDULED:
        # The row is already requeued with its retry count incremented; the
        # Celery retry only schedules the next delivery, with backoff.
        countdown = min(30 * 2 ** max(result.retry_count - 1, 0), 300)
        raise self.retry(countdown=countdown, max_retries=get_settings().analysis_max_retries)
    return result.outcome.value


@celery_app.task(name="analyses.sweep_stale")  # type: ignore[untyped-decorator]
def sweep_stale_analyses() -> int:
    return asyncio.run(_sweep())


async def _evaluate_monitoring_rules() -> dict[str, int]:
    settings = get_settings()
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            service = build_monitoring_service(session, settings)
            try:
                counts = await service.evaluate_active_rules()
                return counts.as_dict()
            finally:
                await service.aclose()
    finally:
        await engine.dispose()


@celery_app.task(name="monitoring.evaluate_rules")  # type: ignore[untyped-decorator]
def evaluate_monitoring_rules() -> dict[str, int]:
    """Thin wrapper: the service isolates each rule's failure from the run."""
    return asyncio.run(_evaluate_monitoring_rules())
