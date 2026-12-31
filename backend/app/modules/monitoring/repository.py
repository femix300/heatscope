import uuid
from datetime import date, datetime
from typing import Protocol, cast

from sqlalchemy import CursorResult, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from app.modules.areas.models import Area
from app.modules.monitoring.models import Alert, MonitoringRule

RULE_SORT_FIELDS = frozenset({"createdAt", "-createdAt", "name", "-name"})
ALERT_SORT_FIELDS = frozenset({"createdAt", "-createdAt"})

RuleWithArea = tuple[MonitoringRule, Area]
AlertWithNames = tuple[Alert, str, str]


class MonitoringRepository(Protocol):
    async def lock_owner(self, owner_id: uuid.UUID) -> None: ...
    async def count_active_rules(
        self, owner_id: uuid.UUID, *, exclude_rule_id: uuid.UUID | None = None
    ) -> int: ...
    async def create_rule(self, rule: MonitoringRule) -> MonitoringRule: ...
    async def get_rule_for_owner(
        self, rule_id: uuid.UUID, owner_id: uuid.UUID
    ) -> RuleWithArea | None: ...
    async def get_rule(self, rule_id: uuid.UUID) -> RuleWithArea | None: ...
    async def get_rule_for_update(
        self, rule_id: uuid.UUID, owner_id: uuid.UUID | None
    ) -> RuleWithArea | None: ...
    async def list_rules_for_owner(
        self,
        owner_id: uuid.UUID,
        offset: int,
        limit: int,
        sort: str,
        *,
        is_active: bool | None,
        area_id: uuid.UUID | None,
    ) -> tuple[list[RuleWithArea], int]: ...
    async def list_active_rule_ids(self, limit: int) -> list[uuid.UUID]: ...
    async def acquire_scheduled_lock(self) -> bool: ...
    async def release_scheduled_lock(self) -> None: ...
    async def update_rule(self, rule: MonitoringRule) -> MonitoringRule: ...
    async def delete_rule(self, rule: MonitoringRule) -> None: ...
    async def create_alert(self, alert: Alert) -> Alert | None: ...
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
    ) -> Alert | None: ...
    async def list_alerts_for_owner(
        self,
        owner_id: uuid.UUID,
        offset: int,
        limit: int,
        sort: str,
        *,
        is_read: bool | None,
        rule_id: uuid.UUID | None,
    ) -> tuple[list[AlertWithNames], int]: ...
    async def count_unread_alerts(self, owner_id: uuid.UUID) -> int: ...
    async def get_alert_for_owner(
        self, alert_id: uuid.UUID, owner_id: uuid.UUID
    ) -> AlertWithNames | None: ...
    async def update_alert(self, alert: Alert) -> Alert: ...
    async def mark_all_alerts_read(self, owner_id: uuid.UUID, read_at: datetime) -> int: ...


class SqlAlchemyMonitoringRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._scheduled_lock_connection: AsyncConnection | None = None

    async def lock_owner(self, owner_id: uuid.UUID) -> None:
        # Serialises create/activate per user so the active-rule cap check
        # and the write cannot interleave. Transaction-scoped, so it
        # releases on commit or rollback with no unlock to forget.
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"heatscope:monitoring:owner:{owner_id}"},
        )

    async def count_active_rules(
        self, owner_id: uuid.UUID, *, exclude_rule_id: uuid.UUID | None = None
    ) -> int:
        conditions = [
            MonitoringRule.owner_id == owner_id,
            MonitoringRule.is_active.is_(True),
        ]
        if exclude_rule_id is not None:
            conditions.append(MonitoringRule.id != exclude_rule_id)
        total = await self._session.scalar(
            select(func.count()).select_from(MonitoringRule).where(*conditions)
        )
        return int(total or 0)

    async def create_rule(self, rule: MonitoringRule) -> MonitoringRule:
        self._session.add(rule)
        await self._session.flush()
        await self._session.refresh(rule)
        return rule

    async def get_rule_for_owner(
        self, rule_id: uuid.UUID, owner_id: uuid.UUID
    ) -> RuleWithArea | None:
        result = await self._session.execute(
            select(MonitoringRule, Area)
            .join(Area, Area.id == MonitoringRule.area_id)
            .where(MonitoringRule.id == rule_id, MonitoringRule.owner_id == owner_id)
        )
        row = result.one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def get_rule(self, rule_id: uuid.UUID) -> RuleWithArea | None:
        result = await self._session.execute(
            select(MonitoringRule, Area)
            .join(Area, Area.id == MonitoringRule.area_id)
            .where(MonitoringRule.id == rule_id)
        )
        row = result.one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def get_rule_for_update(
        self, rule_id: uuid.UUID, owner_id: uuid.UUID | None
    ) -> RuleWithArea | None:
        # The final persist re-reads under row locks on the rule and its
        # area, so a concurrent edit, pause, delete, or area change either
        # commits first (and is seen here) or waits for this evaluation.
        # populate_existing discards any stale identity-map state.
        query = (
            select(MonitoringRule, Area)
            .join(Area, Area.id == MonitoringRule.area_id)
            .where(MonitoringRule.id == rule_id)
            .execution_options(populate_existing=True)
            .with_for_update(of=[MonitoringRule, Area])
        )
        if owner_id is not None:
            query = query.where(MonitoringRule.owner_id == owner_id)
        result = await self._session.execute(query)
        row = result.one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def list_rules_for_owner(
        self,
        owner_id: uuid.UUID,
        offset: int,
        limit: int,
        sort: str,
        *,
        is_active: bool | None,
        area_id: uuid.UUID | None,
    ) -> tuple[list[RuleWithArea], int]:
        conditions = [MonitoringRule.owner_id == owner_id]
        if is_active is not None:
            conditions.append(MonitoringRule.is_active.is_(is_active))
        if area_id is not None:
            conditions.append(MonitoringRule.area_id == area_id)
        total = await self._session.scalar(
            select(func.count()).select_from(MonitoringRule).where(*conditions)
        )
        query = (
            select(MonitoringRule, Area)
            .join(Area, Area.id == MonitoringRule.area_id)
            .where(*conditions)
        )
        if sort == "createdAt":
            query = query.order_by(
                MonitoringRule.__table__.c.created_at.asc(), MonitoringRule.id.asc()
            )
        elif sort == "name":
            query = query.order_by(MonitoringRule.name.asc(), MonitoringRule.id.asc())
        elif sort == "-name":
            query = query.order_by(MonitoringRule.name.desc(), MonitoringRule.id.desc())
        else:
            query = query.order_by(
                MonitoringRule.__table__.c.created_at.desc(), MonitoringRule.id.desc()
            )
        result = await self._session.execute(query.offset(offset).limit(limit))
        return [(row[0], row[1]) for row in result.all()], int(total or 0)

    async def list_active_rule_ids(self, limit: int) -> list[uuid.UUID]:
        # Least-recently-evaluated first (never-evaluated rules first of
        # all), so a batch cap rotates through every active rule instead
        # of starving the tail behind the same early rules each run.
        result = await self._session.execute(
            select(MonitoringRule.id)
            .where(MonitoringRule.is_active.is_(True))
            .order_by(
                MonitoringRule.last_evaluated_at.asc().nulls_first(),
                MonitoringRule.__table__.c.created_at.asc(),
                MonitoringRule.id.asc(),
            )
            .limit(limit)
        )
        return list(result.scalars().all())

    async def acquire_scheduled_lock(self) -> bool:
        # Session-level advisory lock on a dedicated connection: the run
        # commits per rule and releases its session connection during
        # provider calls, so a transaction lock would drop immediately.
        # The dedicated connection holds the lock until release below.
        bind = self._session.bind
        if bind is None:
            raise RuntimeError("monitoring repository session has no bind for the scheduled lock")
        engine = bind if isinstance(bind, AsyncEngine) else bind.engine
        connection = await engine.connect()
        try:
            acquired = await connection.scalar(
                text("SELECT pg_try_advisory_lock(hashtext(:key))"),
                {"key": "heatscope:monitoring:scheduled-evaluation"},
            )
            await connection.commit()
        except BaseException:
            await connection.close()
            raise
        if not acquired:
            await connection.close()
            return False
        self._scheduled_lock_connection = connection
        return True

    async def release_scheduled_lock(self) -> None:
        connection = self._scheduled_lock_connection
        self._scheduled_lock_connection = None
        if connection is None:
            return
        try:
            await connection.execute(
                text("SELECT pg_advisory_unlock(hashtext(:key))"),
                {"key": "heatscope:monitoring:scheduled-evaluation"},
            )
            await connection.commit()
        finally:
            await connection.close()

    async def update_rule(self, rule: MonitoringRule) -> MonitoringRule:
        await self._session.flush()
        await self._session.refresh(rule)
        return rule

    async def delete_rule(self, rule: MonitoringRule) -> None:
        await self._session.delete(rule)
        await self._session.flush()

    async def create_alert(self, alert: Alert) -> Alert | None:
        # A savepoint contains the duplicate-identity conflict so the caller
        # can still persist the rule's evaluation fields in the same commit.
        try:
            async with self._session.begin_nested():
                self._session.add(alert)
                await self._session.flush()
        except IntegrityError as error:
            # Only the dedupe identity is an expected conflict. A foreign
            # key or check failure is a real error and must surface.
            constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            if constraint != "uq_alerts_rule_window_condition":
                raise
            return None
        await self._session.refresh(alert)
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
        result = await self._session.execute(
            select(Alert).where(
                Alert.rule_id == rule_id,
                Alert.area_id == area_id,
                Alert.window_start == window_start,
                Alert.window_end == window_end,
                Alert.metric == metric,
                Alert.operator == operator,
                Alert.threshold_celsius == threshold_celsius,
                Alert.data_mode == data_mode,
                Alert.resolution_meters == resolution_meters,
            )
        )
        return result.scalar_one_or_none()

    async def list_alerts_for_owner(
        self,
        owner_id: uuid.UUID,
        offset: int,
        limit: int,
        sort: str,
        *,
        is_read: bool | None,
        rule_id: uuid.UUID | None,
    ) -> tuple[list[AlertWithNames], int]:
        conditions = [Alert.owner_id == owner_id]
        if is_read is not None:
            conditions.append(Alert.is_read.is_(is_read))
        if rule_id is not None:
            conditions.append(Alert.rule_id == rule_id)
        total = await self._session.scalar(
            select(func.count()).select_from(Alert).where(*conditions)
        )
        query = (
            select(Alert, MonitoringRule.name, Area.name)
            .join(MonitoringRule, MonitoringRule.id == Alert.rule_id)
            .join(Area, Area.id == Alert.area_id)
            .where(*conditions)
        )
        if sort == "createdAt":
            query = query.order_by(Alert.__table__.c.created_at.asc(), Alert.id.asc())
        else:
            query = query.order_by(Alert.__table__.c.created_at.desc(), Alert.id.desc())
        result = await self._session.execute(query.offset(offset).limit(limit))
        return [(row[0], row[1], row[2]) for row in result.all()], int(total or 0)

    async def count_unread_alerts(self, owner_id: uuid.UUID) -> int:
        total = await self._session.scalar(
            select(func.count())
            .select_from(Alert)
            .where(Alert.owner_id == owner_id, Alert.is_read.is_(False))
        )
        return int(total or 0)

    async def get_alert_for_owner(
        self, alert_id: uuid.UUID, owner_id: uuid.UUID
    ) -> AlertWithNames | None:
        result = await self._session.execute(
            select(Alert, MonitoringRule.name, Area.name)
            .join(MonitoringRule, MonitoringRule.id == Alert.rule_id)
            .join(Area, Area.id == Alert.area_id)
            .where(Alert.id == alert_id, Alert.owner_id == owner_id)
        )
        row = result.one_or_none()
        return (row[0], row[1], row[2]) if row is not None else None

    async def update_alert(self, alert: Alert) -> Alert:
        await self._session.flush()
        await self._session.refresh(alert)
        return alert

    async def mark_all_alerts_read(self, owner_id: uuid.UUID, read_at: datetime) -> int:
        result = cast(
            CursorResult[None],
            await self._session.execute(
                update(Alert)
                .where(Alert.owner_id == owner_id, Alert.is_read.is_(False))
                .values(is_read=True, read_at=read_at, updated_at=read_at)
            ),
        )
        return int(result.rowcount or 0)
