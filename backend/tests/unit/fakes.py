import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.modules.analyses.models import (
    Analysis,
    AnalysisCell,
    AnalysisStage,
    AnalysisStatus,
)
from app.modules.api_keys.models import ApiKey
from app.modules.areas.models import Area
from app.modules.auth.models import RefreshSession, User
from app.modules.monitoring.models import Alert, MonitoringRule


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


class FakeMonitoringRepository:
    """In-memory rules/alerts; area deletion cascades like the FKs do."""

    def __init__(self, areas: dict[uuid.UUID, Area]) -> None:
        self._areas = areas
        self.rules: dict[uuid.UUID, MonitoringRule] = {}
        self.alerts: dict[uuid.UUID, Alert] = {}
        self._tick = 0
        self.scheduled_lock_available = True
        self.scheduled_lock_held = False

    def _now(self) -> datetime:
        self._tick += 1
        return datetime(2026, 12, 31, tzinfo=UTC) + timedelta(seconds=self._tick)

    def _cascade_deleted_areas(self) -> None:
        gone = [rule_id for rule_id, rule in self.rules.items() if rule.area_id not in self._areas]
        for rule_id in gone:
            del self.rules[rule_id]
            self.alerts = {
                alert_id: alert
                for alert_id, alert in self.alerts.items()
                if alert.rule_id != rule_id
            }

    async def lock_owner(self, owner_id: uuid.UUID) -> None:
        return None

    async def count_active_rules(
        self, owner_id: uuid.UUID, *, exclude_rule_id: uuid.UUID | None = None
    ) -> int:
        self._cascade_deleted_areas()
        return sum(
            1
            for rule in self.rules.values()
            if rule.owner_id == owner_id and rule.is_active and rule.id != exclude_rule_id
        )

    async def create_rule(self, rule: MonitoringRule) -> MonitoringRule:
        now = self._now()
        rule.created_at = now
        rule.updated_at = now
        self.rules[rule.id] = rule
        return rule

    async def get_rule_for_owner(
        self, rule_id: uuid.UUID, owner_id: uuid.UUID
    ) -> tuple[MonitoringRule, Area] | None:
        self._cascade_deleted_areas()
        rule = self.rules.get(rule_id)
        if rule is None or rule.owner_id != owner_id:
            return None
        return rule, self._areas[rule.area_id]

    async def get_rule(self, rule_id: uuid.UUID) -> tuple[MonitoringRule, Area] | None:
        self._cascade_deleted_areas()
        rule = self.rules.get(rule_id)
        if rule is None:
            return None
        return rule, self._areas[rule.area_id]

    async def get_rule_for_update(
        self, rule_id: uuid.UUID, owner_id: uuid.UUID | None
    ) -> tuple[MonitoringRule, Area] | None:
        self._cascade_deleted_areas()
        rule = self.rules.get(rule_id)
        if rule is None or (owner_id is not None and rule.owner_id != owner_id):
            return None
        return rule, self._areas[rule.area_id]

    async def list_rules_for_owner(
        self,
        owner_id: uuid.UUID,
        offset: int,
        limit: int,
        sort: str,
        *,
        is_active: bool | None,
        area_id: uuid.UUID | None,
    ) -> tuple[list[tuple[MonitoringRule, Area]], int]:
        self._cascade_deleted_areas()
        owned = [
            rule
            for rule in self.rules.values()
            if rule.owner_id == owner_id
            and (is_active is None or rule.is_active is is_active)
            and (area_id is None or rule.area_id == area_id)
        ]
        if sort in {"createdAt", "-createdAt"}:
            owned.sort(key=lambda rule: (rule.created_at, rule.id))
        else:
            owned.sort(key=lambda rule: (rule.name, rule.id))
        if sort.startswith("-"):
            owned.reverse()
        page = owned[offset : offset + limit]
        return [(rule, self._areas[rule.area_id]) for rule in page], len(owned)

    async def list_active_rule_ids(self, limit: int) -> list[uuid.UUID]:
        self._cascade_deleted_areas()
        active = [rule for rule in self.rules.values() if rule.is_active]
        active.sort(
            key=lambda rule: (
                rule.last_evaluated_at is not None,
                rule.last_evaluated_at,
                rule.created_at,
                rule.id,
            )
        )
        return [rule.id for rule in active[:limit]]

    async def acquire_scheduled_lock(self) -> bool:
        if not self.scheduled_lock_available or self.scheduled_lock_held:
            return False
        self.scheduled_lock_held = True
        return True

    async def release_scheduled_lock(self) -> None:
        self.scheduled_lock_held = False

    async def update_rule(self, rule: MonitoringRule) -> MonitoringRule:
        rule.updated_at = self._now()
        self.rules[rule.id] = rule
        return rule

    async def delete_rule(self, rule: MonitoringRule) -> None:
        del self.rules[rule.id]
        self.alerts = {
            alert_id: alert for alert_id, alert in self.alerts.items() if alert.rule_id != rule.id
        }

    async def create_alert(self, alert: Alert) -> Alert | None:
        existing = await self.get_alert_by_identity(
            alert.rule_id,
            alert.area_id,
            alert.window_start,
            alert.window_end,
            alert.metric,
            alert.operator,
            alert.threshold_celsius,
            alert.data_mode,
            alert.resolution_meters,
        )
        if existing is not None:
            return None
        now = self._now()
        alert.created_at = now
        alert.updated_at = now
        self.alerts[alert.id] = alert
        return alert

    async def get_alert_by_identity(
        self,
        rule_id: uuid.UUID,
        area_id: uuid.UUID,
        window_start: date,
        window_end: date,
        metric: str,
        operator: str,
        threshold_celsius: float,
        data_mode: str,
        resolution_meters: int,
    ) -> Alert | None:
        return next(
            (
                alert
                for alert in self.alerts.values()
                if alert.rule_id == rule_id
                and alert.area_id == area_id
                and alert.window_start == window_start
                and alert.window_end == window_end
                and alert.metric == metric
                and alert.operator == operator
                and alert.threshold_celsius == threshold_celsius
                and alert.data_mode == data_mode
                and alert.resolution_meters == resolution_meters
            ),
            None,
        )

    async def list_alerts_for_owner(
        self,
        owner_id: uuid.UUID,
        offset: int,
        limit: int,
        sort: str,
        *,
        is_read: bool | None,
        rule_id: uuid.UUID | None,
    ) -> tuple[list[tuple[Alert, str, str]], int]:
        self._cascade_deleted_areas()
        owned = [
            alert
            for alert in self.alerts.values()
            if alert.owner_id == owner_id
            and (is_read is None or alert.is_read is is_read)
            and (rule_id is None or alert.rule_id == rule_id)
        ]
        owned.sort(key=lambda alert: (alert.created_at, alert.id))
        if sort.startswith("-"):
            owned.reverse()
        page = owned[offset : offset + limit]
        return [
            (alert, self.rules[alert.rule_id].name, self._areas[alert.area_id].name)
            for alert in page
        ], len(owned)

    async def count_unread_alerts(self, owner_id: uuid.UUID) -> int:
        self._cascade_deleted_areas()
        return sum(
            1 for alert in self.alerts.values() if alert.owner_id == owner_id and not alert.is_read
        )

    async def get_alert_for_owner(
        self, alert_id: uuid.UUID, owner_id: uuid.UUID
    ) -> tuple[Alert, str, str] | None:
        self._cascade_deleted_areas()
        alert = self.alerts.get(alert_id)
        if alert is None or alert.owner_id != owner_id:
            return None
        return alert, self.rules[alert.rule_id].name, self._areas[alert.area_id].name

    async def update_alert(self, alert: Alert) -> Alert:
        alert.updated_at = self._now()
        self.alerts[alert.id] = alert
        return alert

    async def mark_all_alerts_read(self, owner_id: uuid.UUID, read_at: datetime) -> int:
        self._cascade_deleted_areas()
        updated = 0
        for alert in self.alerts.values():
            if alert.owner_id == owner_id and not alert.is_read:
                alert.is_read = True
                alert.read_at = read_at
                alert.updated_at = read_at
                updated += 1
        return updated


class FakeApiKeyRepository:
    """In-memory keys; prefix uniqueness mirrors the database constraint."""

    def __init__(self, users: dict[uuid.UUID, User] | None = None) -> None:
        self._users = users if users is not None else {}
        self.keys: dict[uuid.UUID, ApiKey] = {}
        self._tick = 0

    def _now(self) -> datetime:
        self._tick += 1
        return datetime(2027, 1, 2, tzinfo=UTC) + timedelta(seconds=self._tick)

    async def lock_owner(self, owner_id: uuid.UUID) -> None:
        return None

    async def count_active(self, owner_id: uuid.UUID, now: datetime) -> int:
        return sum(
            1
            for key in self.keys.values()
            if key.owner_id == owner_id
            and key.revoked_at is None
            and (key.expires_at is None or key.expires_at > now)
        )

    async def create(self, api_key: ApiKey) -> ApiKey:
        now = self._now()
        api_key.created_at = now
        api_key.updated_at = now
        self.keys[api_key.id] = api_key
        return api_key

    async def list_for_owner(self, owner_id: uuid.UUID) -> list[ApiKey]:
        owned = [key for key in self.keys.values() if key.owner_id == owner_id]
        owned.sort(key=lambda key: (key.created_at, key.id), reverse=True)
        return owned

    async def get_for_owner(self, key_id: uuid.UUID, owner_id: uuid.UUID) -> ApiKey | None:
        key = self.keys.get(key_id)
        if key is None or key.owner_id != owner_id:
            return None
        return key

    async def get_by_prefix(self, prefix: str) -> tuple[ApiKey, User] | None:
        key = next((k for k in self.keys.values() if k.prefix == prefix), None)
        if key is None or key.owner_id not in self._users:
            return None
        return key, self._users[key.owner_id]

    async def update(self, api_key: ApiKey) -> ApiKey:
        api_key.updated_at = self._now()
        self.keys[api_key.id] = api_key
        return api_key
