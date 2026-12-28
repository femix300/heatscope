import uuid
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analyses.models import (
    Analysis,
    AnalysisCell,
    AnalysisStage,
    AnalysisStatus,
)


class AnalysisRepository(Protocol):
    async def create(self, analysis: Analysis) -> Analysis: ...
    async def get_by_id_for_owner(
        self, analysis_id: uuid.UUID, owner_id: uuid.UUID
    ) -> Analysis | None: ...
    async def get_by_id(self, analysis_id: uuid.UUID) -> Analysis | None: ...
    async def get_by_idempotency_key(
        self, owner_id: uuid.UUID, idempotency_key: str
    ) -> Analysis | None: ...
    async def claim(self, analysis_id: uuid.UUID, now: datetime) -> bool: ...
    async def set_stage(
        self, analysis_id: uuid.UUID, stage: AnalysisStage, now: datetime
    ) -> bool: ...
    async def complete(
        self,
        analysis_id: uuid.UUID,
        cells: list[AnalysisCell],
        provenance: dict[str, Any],
        statistics: dict[str, Any],
        now: datetime,
    ) -> bool: ...
    async def fail(
        self, analysis_id: uuid.UUID, error_code: str, error_message: str, now: datetime
    ) -> bool: ...
    async def requeue_for_retry(
        self, analysis_id: uuid.UUID, error_code: str, error_message: str, now: datetime
    ) -> int | None: ...
    async def list_cells(self, analysis_id: uuid.UUID) -> list[AnalysisCell]: ...
    async def list_stale_queued(self, cutoff: datetime, limit: int) -> list[uuid.UUID]: ...
    async def reset_stale_running(self, cutoff: datetime, now: datetime) -> list[uuid.UUID]: ...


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

    async def claim(self, analysis_id: uuid.UUID, now: datetime) -> bool:
        # One conditional update is the claim: duplicate task delivery finds
        # the row already running and matches zero rows, so an analysis
        # cannot run twice or duplicate its cells.
        result = await self._session.execute(
            update(Analysis)
            .where(Analysis.id == analysis_id, Analysis.status == AnalysisStatus.QUEUED)
            .values(
                status=AnalysisStatus.RUNNING,
                stage=AnalysisStage.GRIDDING,
                started_at=now,
                heartbeat_at=now,
                completed_at=None,
            )
            .returning(Analysis.id)
        )
        return result.scalar_one_or_none() is not None

    async def set_stage(self, analysis_id: uuid.UUID, stage: AnalysisStage, now: datetime) -> bool:
        result = await self._session.execute(
            update(Analysis)
            .where(Analysis.id == analysis_id, Analysis.status == AnalysisStatus.RUNNING)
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
    ) -> bool:
        # Cells, provenance, statistics, and the terminal transition commit
        # together in the service's transaction; replacing cells rather than
        # appending keeps a retry after partial failure from duplicating.
        await self._session.execute(
            delete(AnalysisCell).where(AnalysisCell.analysis_id == analysis_id)
        )
        self._session.add_all(cells)
        result = await self._session.execute(
            update(Analysis)
            .where(Analysis.id == analysis_id, Analysis.status == AnalysisStatus.RUNNING)
            .values(
                status=AnalysisStatus.SUCCEEDED,
                stage=AnalysisStage.COMPLETED,
                provenance=provenance,
                statistics=statistics,
                error_code=None,
                error_message=None,
                completed_at=now,
                heartbeat_at=now,
            )
            .returning(Analysis.id)
        )
        if result.scalar_one_or_none() is None:
            await self._session.rollback()
            return False
        await self._session.flush()
        return True

    async def fail(
        self, analysis_id: uuid.UUID, error_code: str, error_message: str, now: datetime
    ) -> bool:
        result = await self._session.execute(
            update(Analysis)
            .where(Analysis.id == analysis_id, Analysis.status == AnalysisStatus.RUNNING)
            .values(
                status=AnalysisStatus.FAILED,
                stage=AnalysisStage.FAILED,
                error_code=error_code,
                error_message=error_message,
                completed_at=now,
                heartbeat_at=now,
            )
            .returning(Analysis.id)
        )
        return result.scalar_one_or_none() is not None

    async def requeue_for_retry(
        self, analysis_id: uuid.UUID, error_code: str, error_message: str, now: datetime
    ) -> int | None:
        result = await self._session.execute(
            update(Analysis)
            .where(Analysis.id == analysis_id, Analysis.status == AnalysisStatus.RUNNING)
            .values(
                status=AnalysisStatus.QUEUED,
                stage=AnalysisStage.QUEUED,
                retry_count=Analysis.retry_count + 1,
                error_code=error_code,
                error_message=error_message,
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

    async def list_stale_queued(self, cutoff: datetime, limit: int) -> list[uuid.UUID]:
        result = await self._session.execute(
            select(Analysis.id)
            .where(
                Analysis.status == AnalysisStatus.QUEUED,
                Analysis.created_at < cutoff,
            )
            .order_by(Analysis.created_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def reset_stale_running(self, cutoff: datetime, now: datetime) -> list[uuid.UUID]:
        # A running row with an old heartbeat means the worker died mid-job;
        # returning it to queued lets the sweeper re-enqueue it. The claim
        # still protects against the original worker being merely slow past
        # the threshold and finishing later: its terminal update matches
        # only from running, and by then the retry owns the row.
        result = await self._session.execute(
            update(Analysis)
            .where(
                Analysis.status == AnalysisStatus.RUNNING,
                Analysis.heartbeat_at < cutoff,
            )
            .values(
                status=AnalysisStatus.QUEUED,
                stage=AnalysisStage.QUEUED,
                started_at=None,
                heartbeat_at=now,
            )
            .returning(Analysis.id)
        )
        return list(result.scalars().all())
