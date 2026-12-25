import uuid
from datetime import datetime
from typing import Protocol

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import RefreshSession, User


class UserRepository(Protocol):
    async def get_by_email(self, email: str) -> User | None: ...
    async def get_by_id(self, user_id: uuid.UUID) -> User | None: ...
    async def create(self, user: User) -> User: ...
    async def update_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None: ...


class RefreshSessionRepository(Protocol):
    async def create(self, session: RefreshSession) -> RefreshSession: ...
    async def get_by_token_hash(self, token_hash: str) -> RefreshSession | None: ...
    async def mark_used(self, session_id: uuid.UUID, used_at: datetime) -> None: ...
    async def revoke_family(self, family_id: uuid.UUID, revoked_at: datetime) -> None: ...
    async def revoke(self, session_id: uuid.UUID, revoked_at: datetime) -> None: ...


class SqlAlchemyUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_email(self, email: str) -> User | None:
        result = await self._session.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        return await self._session.get(User, user_id)

    async def create(self, user: User) -> User:
        self._session.add(user)
        await self._session.flush()
        await self._session.refresh(user)
        return user

    async def update_password_hash(self, user_id: uuid.UUID, password_hash: str) -> None:
        await self._session.execute(
            update(User).where(User.id == user_id).values(password_hash=password_hash)
        )


class SqlAlchemyRefreshSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, session: RefreshSession) -> RefreshSession:
        self._session.add(session)
        await self._session.flush()
        await self._session.refresh(session)
        return session

    async def get_by_token_hash(self, token_hash: str) -> RefreshSession | None:
        result = await self._session.execute(
            select(RefreshSession).where(RefreshSession.token_hash == token_hash)
        )
        return result.scalar_one_or_none()

    async def mark_used(self, session_id: uuid.UUID, used_at: datetime) -> None:
        await self._session.execute(
            update(RefreshSession).where(RefreshSession.id == session_id).values(used_at=used_at)
        )

    async def revoke_family(self, family_id: uuid.UUID, revoked_at: datetime) -> None:
        await self._session.execute(
            update(RefreshSession)
            .where(
                RefreshSession.family_id == family_id,
                RefreshSession.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
        )

    async def revoke(self, session_id: uuid.UUID, revoked_at: datetime) -> None:
        await self._session.execute(
            update(RefreshSession)
            .where(RefreshSession.id == session_id, RefreshSession.revoked_at.is_(None))
            .values(revoked_at=revoked_at)
        )
