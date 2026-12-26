import uuid
from datetime import UTC, datetime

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
