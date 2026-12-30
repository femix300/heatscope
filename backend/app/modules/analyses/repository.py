import uuid
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analyses.models import (
    Analysis,
    AnalysisCell,
    AnalysisStage,
    AnalysisStatus,
)

SORT_FIELDS = frozenset({"createdAt", "-createdAt", "name", "-name", "status", "-status"})


class AnalysisRepository(Protocol):
    async def create(self, analysis: Analysis) -> Analysis: ...
    async def get_by_id_for_owner(
        self, analysis_id: uuid.UUID, owner_id: uuid.UUID
    ) -> Analysis | None: ...
    async def list_for_owner(
        self,
        owner_id: uuid.UUID,
        offset: int,
        limit: int,
        sort: str,
        *,
        status: AnalysisStatus | None,
        area_id: uuid.UUID | None,
    ) -> tuple[list[Analysis], int]: ...
    async def get_by_id(self, analysis_id: uuid.UUID) -> Analysis | None: ...
    async def get_by_idempotency_key(
        self, owner_id: uuid.UUID, idempotency_key: str
    ) -> Analysis | None: ...
    async def lock_owner(self, owner_id: uuid.UUID) -> None: ...
    async def count_active(self, owner_id: uuid.UUID) -> int: ...
    async def claim(
        self, analysis_id: uuid.UUID, now: datetime, attempt_token: uuid.UUID
    ) -> bool: ...
    async def set_stage(
        self,
        analysis_id: uuid.UUID,
        stage: AnalysisStage,
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool: ...
    async def complete(
        self,
        analysis_id: uuid.UUID,
        cells: list[AnalysisCell],
        provenance: dict[str, Any],
        statistics: dict[str, Any],
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool: ...
    async def fail(
        self,
        analysis_id: uuid.UUID,
        error_code: str,
        error_message: str,
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool: ...
    async def requeue_for_retry(
        self,
        analysis_id: uuid.UUID,
        error_code: str,
        error_message: str,
        now: datetime,
        next_attempt_at: datetime,
        attempt_token: uuid.UUID,
    ) -> int | None: ...
    async def list_cells(self, analysis_id: uuid.UUID) -> list[AnalysisCell]: ...
    async def claim_stale_queued(
        self, cutoff: datetime, now: datetime, limit: int
    ) -> list[uuid.UUID]: ...
    async def reset_stale_running(
        self, cutoff: datetime, now: datetime, max_retries: int
    ) -> list[uuid.UUID]: ...


class SqlAlchemyAnalysisRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, analysis: Analysis) -> Analysis:
        self._session.add(analysis)
        await self._session.flush()
        await self._session.refresh(analysis)
        return analysis

    async def get_by_id_for_owner(
        self, analysis_id: uuid.UUID, owner_id: uuid.UUID
    ) -> Analysis | None:
        result = await self._session.execute(
            select(Analysis).where(Analysis.id == analysis_id, Analysis.owner_id == owner_id)
        )
        return result.scalar_one_or_none()

    async def list_for_owner(
        self,
        owner_id: uuid.UUID,
        offset: int,
        limit: int,
        sort: str,
        *,
        status: AnalysisStatus | None,
        area_id: uuid.UUID | None,
    ) -> tuple[list[Analysis], int]:
        # Ownership is the first condition, so a filter naming another
        # user's area matches nothing instead of confirming it exists.
        conditions = [Analysis.owner_id == owner_id]
        if status is not None:
            conditions.append(Analysis.status == status)
        if area_id is not None:
            conditions.append(Analysis.area_id == area_id)
        total = await self._session.scalar(
            select(func.count()).select_from(Analysis).where(*conditions)
        )
        query = select(Analysis).where(*conditions)
        # The id tie-break follows the sort direction, as on areas, so
        # equal primary values cannot repeat or skip across pages.
        if sort == "createdAt":
            query = query.order_by(Analysis.__table__.c.created_at.asc(), Analysis.id.asc())
        elif sort == "name":
            query = query.order_by(Analysis.name.asc(), Analysis.id.asc())
        elif sort == "-name":
            query = query.order_by(Analysis.name.desc(), Analysis.id.desc())
        elif sort == "status":
            query = query.order_by(Analysis.status.asc(), Analysis.id.asc())
        elif sort == "-status":
            query = query.order_by(Analysis.status.desc(), Analysis.id.desc())
        else:
            query = query.order_by(Analysis.__table__.c.created_at.desc(), Analysis.id.desc())
        result = await self._session.execute(query.offset(offset).limit(limit))
        return list(result.scalars().all()), int(total or 0)

    async def get_by_id(self, analysis_id: uuid.UUID) -> Analysis | None:
        # Worker path only; HTTP reads always go through the owner-scoped query.
        result = await self._session.execute(select(Analysis).where(Analysis.id == analysis_id))
        return result.scalar_one_or_none()

    async def get_by_idempotency_key(
        self, owner_id: uuid.UUID, idempotency_key: str
    ) -> Analysis | None:
        result = await self._session.execute(
            select(Analysis).where(
                Analysis.owner_id == owner_id,
                Analysis.idempotency_key == idempotency_key,
            )
        )
        return result.scalar_one_or_none()

    async def lock_owner(self, owner_id: uuid.UUID) -> None:
        # Serialises concurrent submissions per user so the active-count
        # quota check and the insert cannot interleave. Transaction-scoped:
        # the lock releases on commit or rollback with no unlock to forget.
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"heatscope:analyses:owner:{owner_id}"},
        )

    async def count_active(self, owner_id: uuid.UUID) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(Analysis)
            .where(
                Analysis.owner_id == owner_id,
                Analysis.status.in_([AnalysisStatus.QUEUED, AnalysisStatus.RUNNING]),
            )
        )
        return int(result.scalar_one())

    async def claim(self, analysis_id: uuid.UUID, now: datetime, attempt_token: uuid.UUID) -> bool:
        # One conditional update is the claim: duplicate delivery finds the
        # row already running, and a retry delivered before its backoff has
        # elapsed finds it not yet due; both match zero rows. The attempt
        # token fences every later transition of this attempt.
        result = await self._session.execute(
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == AnalysisStatus.QUEUED,
                or_(Analysis.next_attempt_at.is_(None), Analysis.next_attempt_at <= now),
            )
            .values(
                status=AnalysisStatus.RUNNING,
                stage=AnalysisStage.GRIDDING,
                attempt_token=attempt_token,
                error_code=None,
                error_message=None,
                started_at=now,
                heartbeat_at=now,
                completed_at=None,
            )
            .returning(Analysis.id)
        )
        return result.scalar_one_or_none() is not None

    async def set_stage(
        self,
        analysis_id: uuid.UUID,
        stage: AnalysisStage,
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool:
        result = await self._session.execute(
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == AnalysisStatus.RUNNING,
                Analysis.attempt_token == attempt_token,
            )
            .values(stage=stage, heartbeat_at=now)
            .returning(Analysis.id)
        )
        return result.scalar_one_or_none() is not None

    async def complete(
        self,
        analysis_id: uuid.UUID,
        cells: list[AnalysisCell],
        provenance: dict[str, Any],
        statistics: dict[str, Any],
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool:
        # Ownership is checked by the conditional update before any cell is
        # touched: a fenced-out attempt must not delete or replace the cells
        # of the attempt that now owns the row. Cells, provenance,
        # statistics, and the terminal transition then commit together in
        # the service's transaction.
        result = await self._session.execute(
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == AnalysisStatus.RUNNING,
                Analysis.attempt_token == attempt_token,
            )
            .values(
                status=AnalysisStatus.SUCCEEDED,
                stage=AnalysisStage.COMPLETED,
                provenance=provenance,
                statistics=statistics,
                error_code=None,
                error_message=None,
                attempt_token=None,
                next_attempt_at=None,
                completed_at=now,
                heartbeat_at=now,
            )
            .returning(Analysis.id)
        )
        if result.scalar_one_or_none() is None:
            await self._session.rollback()
            return False
        await self._session.execute(
            delete(AnalysisCell).where(AnalysisCell.analysis_id == analysis_id)
        )
        self._session.add_all(cells)
        await self._session.flush()
        return True

    async def fail(
        self,
        analysis_id: uuid.UUID,
        error_code: str,
        error_message: str,
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool:
        result = await self._session.execute(
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == AnalysisStatus.RUNNING,
                Analysis.attempt_token == attempt_token,
            )
            .values(
                status=AnalysisStatus.FAILED,
                stage=AnalysisStage.FAILED,
                error_code=error_code,
                error_message=error_message,
                attempt_token=None,
                next_attempt_at=None,
                completed_at=now,
                heartbeat_at=now,
            )
            .returning(Analysis.id)
        )
        return result.scalar_one_or_none() is not None

    async def requeue_for_retry(
        self,
        analysis_id: uuid.UUID,
        error_code: str,
        error_message: str,
        now: datetime,
        next_attempt_at: datetime,
        attempt_token: uuid.UUID,
    ) -> int | None:
        result = await self._session.execute(
            update(Analysis)
            .where(
                Analysis.id == analysis_id,
                Analysis.status == AnalysisStatus.RUNNING,
                Analysis.attempt_token == attempt_token,
            )
            .values(
                status=AnalysisStatus.QUEUED,
                stage=AnalysisStage.QUEUED,
                retry_count=Analysis.retry_count + 1,
                error_code=error_code,
                error_message=error_message,
                attempt_token=None,
                queued_at=now,
                next_attempt_at=next_attempt_at,
                started_at=None,
                heartbeat_at=now,
            )
            .returning(Analysis.retry_count)
        )
        retry_count = result.scalar_one_or_none()
        return int(retry_count) if retry_count is not None else None

    async def list_cells(self, analysis_id: uuid.UUID) -> list[AnalysisCell]:
        result = await self._session.execute(
            select(AnalysisCell)
            .where(AnalysisCell.analysis_id == analysis_id)
            .order_by(AnalysisCell.cell_index.asc())
        )
        return list(result.scalars().all())

    async def claim_stale_queued(
        self, cutoff: datetime, now: datetime, limit: int
    ) -> list[uuid.UUID]:
        # Claiming bumps queued_at in the same update that selects the ids,
        # so two sweepers cannot both re-enqueue the same row and a row
        # whose task is merely slow is not re-enqueued every sweep. Rows
        # still inside their retry backoff are not due and stay untouched.
        stale = (
            select(Analysis.id)
            .where(
                Analysis.status == AnalysisStatus.QUEUED,
                Analysis.queued_at < cutoff,
                or_(Analysis.next_attempt_at.is_(None), Analysis.next_attempt_at <= now),
            )
            .order_by(Analysis.queued_at.asc())
            .limit(limit)
            .scalar_subquery()
        )
        result = await self._session.execute(
            update(Analysis)
            .where(Analysis.id.in_(stale))
            .values(queued_at=now)
            .returning(Analysis.id)
        )
        return list(result.scalars().all())

    async def reset_stale_running(
        self, cutoff: datetime, now: datetime, max_retries: int
    ) -> list[uuid.UUID]:
        # A running row with an old heartbeat means the worker died mid-job.
        # Each reset consumes a retry, so a job that reliably kills its
        # worker fails terminally instead of looping forever. Clearing the
        # attempt token fences the dead worker if it was merely slow: its
        # later transitions match zero rows.
        await self._session.execute(
            update(Analysis)
            .where(
                Analysis.status == AnalysisStatus.RUNNING,
                Analysis.heartbeat_at < cutoff,
                Analysis.retry_count >= max_retries,
            )
            .values(
                status=AnalysisStatus.FAILED,
                stage=AnalysisStage.FAILED,
                error_code="INTERNAL_ERROR",
                error_message="Analysis worker was lost repeatedly.",
                attempt_token=None,
                next_attempt_at=None,
                completed_at=now,
                heartbeat_at=now,
            )
        )
        result = await self._session.execute(
            update(Analysis)
            .where(
                Analysis.status == AnalysisStatus.RUNNING,
                Analysis.heartbeat_at < cutoff,
                Analysis.retry_count < max_retries,
            )
            .values(
                status=AnalysisStatus.QUEUED,
                stage=AnalysisStage.QUEUED,
                retry_count=Analysis.retry_count + 1,
                attempt_token=None,
                queued_at=now,
                next_attempt_at=None,
                started_at=None,
                heartbeat_at=now,
            )
            .returning(Analysis.id)
        )
        return list(result.scalars().all())
