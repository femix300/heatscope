import uuid
from datetime import UTC, datetime
from typing import Any

from app.modules.analyses.models import (
    Analysis,
    AnalysisCell,
    AnalysisStage,
    AnalysisStatus,
)
from app.modules.areas.models import Area
from app.modules.auth.models import RefreshSession, User


class FakeUnitOfWork:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.releases = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1

    async def release(self) -> None:
        self.releases += 1


class FakeUserRepository:
    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}

    async def get_by_email(self, email: str) -> User | None:
        return next((u for u in self.users.values() if u.email == email), None)

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return self.users.get(user_id)

    async def create(self, user: User) -> User:
        now = datetime.now(UTC)
        user.created_at = now
        user.updated_at = now
        self.users[user.id] = user
        return user

    async def update_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        self.users[user_id].password_hash = password_hash


class FakeRefreshSessionRepository:
    def __init__(self) -> None:
        self.sessions: dict[uuid.UUID, RefreshSession] = {}

    async def create(self, session: RefreshSession) -> RefreshSession:
        now = datetime.now(UTC)
        session.created_at = now
        session.updated_at = now
        self.sessions[session.id] = session
        return session

    async def get_by_token_hash(self, token_hash: str) -> RefreshSession | None:
        return next((s for s in self.sessions.values() if s.token_hash == token_hash), None)

    async def lock_family(self, family_id: uuid.UUID) -> None:
        # Single-threaded fake: consume below is the atomic step, and it never
        # awaits between checking and marking, so no lock is needed here.
        return None

    async def consume(self, token_hash: str, used_at: datetime) -> RefreshSession | None:
        session = await self.get_by_token_hash(token_hash)
        if (
            session is None
            or session.used_at is not None
            or session.revoked_at is not None
            or session.expires_at <= used_at
        ):
            return None
        session.used_at = used_at
        return session

    async def revoke_family(self, family_id: uuid.UUID, revoked_at: datetime) -> None:
        for session in self.sessions.values():
            if session.family_id == family_id and session.revoked_at is None:
                session.revoked_at = revoked_at


class FakeAreaRepository:
    def __init__(self) -> None:
        self.areas: dict[uuid.UUID, Area] = {}

    async def create(self, area: Area) -> Area:
        now = datetime.now(UTC)
        area.created_at = now
        area.updated_at = now
        self.areas[area.id] = area
        return area

    async def get_by_id_for_owner(self, area_id: uuid.UUID, owner_id: uuid.UUID) -> Area | None:
        area = self.areas.get(area_id)
        if area is None or area.owner_id != owner_id:
            return None
        return area

    async def list_for_owner(
        self, owner_id: uuid.UUID, offset: int, limit: int, sort: str
    ) -> tuple[list[Area], int]:
        owned = [a for a in self.areas.values() if a.owner_id == owner_id]
        owned.sort(key=lambda a: a.name if "name" in sort else a.created_at)
        if sort.startswith("-"):
            owned.reverse()
        return owned[offset : offset + limit], len(owned)

    async def update(self, area: Area) -> Area:
        area.updated_at = datetime.now(UTC)
        self.areas[area.id] = area
        return area

    async def delete(self, area: Area) -> None:
        del self.areas[area.id]


class FakeAnalysisRepository:
    """In-memory analyses with the same conditional-transition semantics."""

    def __init__(self) -> None:
        self.analyses: dict[uuid.UUID, Analysis] = {}
        self.cells: dict[uuid.UUID, list[AnalysisCell]] = {}

    async def create(self, analysis: Analysis) -> Analysis:
        now = datetime.now(UTC)
        analysis.created_at = now
        analysis.updated_at = now
        if analysis.queued_at is None:
            analysis.queued_at = now
        self.analyses[analysis.id] = analysis
        return analysis

    async def get_by_id_for_owner(
        self, analysis_id: uuid.UUID, owner_id: uuid.UUID
    ) -> Analysis | None:
        analysis = self.analyses.get(analysis_id)
        if analysis is None or analysis.owner_id != owner_id:
            return None
        return analysis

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
        owned = [
            analysis
            for analysis in self.analyses.values()
            if analysis.owner_id == owner_id
            and (status is None or analysis.status == status)
            and (area_id is None or analysis.area_id == area_id)
        ]
        # Mirrors the SQL ordering, id tie-break included, so unit tests
        # assert the same page contents integration tests see.
        if sort in {"createdAt", "-createdAt"}:
            owned.sort(key=lambda analysis: (analysis.created_at, analysis.id))
        elif sort in {"name", "-name"}:
            owned.sort(key=lambda analysis: (analysis.name, analysis.id))
        else:
            owned.sort(key=lambda analysis: (analysis.status, analysis.id))
        if sort.startswith("-"):
            owned.reverse()
        return owned[offset : offset + limit], len(owned)

    async def get_by_id(self, analysis_id: uuid.UUID) -> Analysis | None:
        return self.analyses.get(analysis_id)

    async def get_by_idempotency_key(
        self, owner_id: uuid.UUID, idempotency_key: str
    ) -> Analysis | None:
        return next(
            (
                a
                for a in self.analyses.values()
                if a.owner_id == owner_id and a.idempotency_key == idempotency_key
            ),
            None,
        )

    async def lock_owner(self, owner_id: uuid.UUID) -> None:
        # Single-threaded fake: count_active and create never await between
        # checking and inserting, so no lock is needed here.
        return None

    async def count_active(self, owner_id: uuid.UUID) -> int:
        return sum(
            1
            for a in self.analyses.values()
            if a.owner_id == owner_id
            and a.status in {AnalysisStatus.QUEUED, AnalysisStatus.RUNNING}
        )

    async def claim(self, analysis_id: uuid.UUID, now: datetime, attempt_token: uuid.UUID) -> bool:
        analysis = self.analyses.get(analysis_id)
        if analysis is None or analysis.status != AnalysisStatus.QUEUED:
            return False
        if analysis.next_attempt_at is not None and analysis.next_attempt_at > now:
            return False
        analysis.status = AnalysisStatus.RUNNING
        analysis.stage = AnalysisStage.GRIDDING
        analysis.attempt_token = attempt_token
        analysis.error_code = None
        analysis.error_message = None
        analysis.started_at = now
        analysis.heartbeat_at = now
        analysis.completed_at = None
        return True

    def _owned(self, analysis_id: uuid.UUID, attempt_token: uuid.UUID) -> Analysis | None:
        analysis = self.analyses.get(analysis_id)
        if (
            analysis is None
            or analysis.status != AnalysisStatus.RUNNING
            or analysis.attempt_token != attempt_token
        ):
            return None
        return analysis

    async def set_stage(
        self,
        analysis_id: uuid.UUID,
        stage: AnalysisStage,
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool:
        analysis = self._owned(analysis_id, attempt_token)
        if analysis is None:
            return False
        analysis.stage = stage
        analysis.heartbeat_at = now
        return True

    async def complete(
        self,
        analysis_id: uuid.UUID,
        cells: list[AnalysisCell],
        provenance: dict[str, Any],
        statistics: dict[str, Any],
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool:
        analysis = self._owned(analysis_id, attempt_token)
        if analysis is None:
            return False
        self.cells[analysis_id] = list(cells)
        analysis.status = AnalysisStatus.SUCCEEDED
        analysis.stage = AnalysisStage.COMPLETED
        analysis.provenance = provenance
        analysis.statistics = statistics
        analysis.error_code = None
        analysis.error_message = None
        analysis.attempt_token = None
        analysis.next_attempt_at = None
        analysis.completed_at = now
        analysis.heartbeat_at = now
        return True

    async def fail(
        self,
        analysis_id: uuid.UUID,
        error_code: str,
        error_message: str,
        now: datetime,
        attempt_token: uuid.UUID,
    ) -> bool:
        analysis = self._owned(analysis_id, attempt_token)
        if analysis is None:
            return False
        analysis.status = AnalysisStatus.FAILED
        analysis.stage = AnalysisStage.FAILED
        analysis.error_code = error_code
        analysis.error_message = error_message
        analysis.attempt_token = None
        analysis.next_attempt_at = None
        analysis.completed_at = now
        analysis.heartbeat_at = now
        return True

    async def requeue_for_retry(
        self,
        analysis_id: uuid.UUID,
        error_code: str,
        error_message: str,
        now: datetime,
        next_attempt_at: datetime,
        attempt_token: uuid.UUID,
    ) -> int | None:
        analysis = self._owned(analysis_id, attempt_token)
        if analysis is None:
            return None
        analysis.status = AnalysisStatus.QUEUED
        analysis.stage = AnalysisStage.QUEUED
        analysis.retry_count += 1
        analysis.error_code = error_code
        analysis.error_message = error_message
        analysis.attempt_token = None
        analysis.queued_at = now
        analysis.next_attempt_at = next_attempt_at
        analysis.started_at = None
        analysis.heartbeat_at = now
        return analysis.retry_count

    async def list_cells(self, analysis_id: uuid.UUID) -> list[AnalysisCell]:
        return sorted(self.cells.get(analysis_id, []), key=lambda cell: cell.cell_index)

    async def claim_stale_queued(
        self, cutoff: datetime, now: datetime, limit: int
    ) -> list[uuid.UUID]:
        stale = sorted(
            (
                a
                for a in self.analyses.values()
                if a.status == AnalysisStatus.QUEUED
                and a.queued_at < cutoff
                and (a.next_attempt_at is None or a.next_attempt_at <= now)
            ),
            key=lambda a: a.queued_at,
        )[:limit]
        for analysis in stale:
            analysis.queued_at = now
        return [a.id for a in stale]

    async def reset_stale_running(
        self, cutoff: datetime, now: datetime, max_retries: int
    ) -> list[uuid.UUID]:
        reset: list[uuid.UUID] = []
        for analysis in self.analyses.values():
            if (
                analysis.status != AnalysisStatus.RUNNING
                or analysis.heartbeat_at is None
                or analysis.heartbeat_at >= cutoff
            ):
                continue
            analysis.attempt_token = None
            analysis.next_attempt_at = None
            analysis.heartbeat_at = now
            if analysis.retry_count >= max_retries:
                analysis.status = AnalysisStatus.FAILED
                analysis.stage = AnalysisStage.FAILED
                analysis.error_code = "INTERNAL_ERROR"
                analysis.error_message = "Analysis worker was lost repeatedly."
                analysis.completed_at = now
                continue
            analysis.status = AnalysisStatus.QUEUED
            analysis.stage = AnalysisStage.QUEUED
            analysis.retry_count += 1
            analysis.queued_at = now
            analysis.started_at = None
            reset.append(analysis.id)
        return reset
