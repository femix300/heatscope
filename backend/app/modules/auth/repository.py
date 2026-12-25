import uuid
from datetime import datetime
from typing import Protocol

from sqlalchemy import func, select, update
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
    async def lock_family(self, family_id: uuid.UUID) -> None: ...
    async def consume(self, token_hash: str, used_at: datetime) -> RefreshSession | None: ...
    async def revoke_family(self, family_id: uuid.UUID, revoked_at: datetime) -> None: ...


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
        # populate_existing: a re-read after waiting on the family lock must see
        # the row as committed by the lock holder, not the identity-map copy.
        result = await self._session.execute(
            select(RefreshSession)
            .where(RefreshSession.token_hash == token_hash)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def lock_family(self, family_id: uuid.UUID) -> None:
        # Transaction-scoped, so commit or rollback releases it; serialises
        # refresh, logout and reuse-revocation for one login family.
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(str(family_id), 0)))
        )

    async def consume(self, token_hash: str, used_at: datetime) -> RefreshSession | None:
        # The predicates are the single-use guarantee: a concurrent consume of
        # the same token matches zero rows instead of also succeeding.
        result = await self._session.execute(
            update(RefreshSession)
            .where(
                RefreshSession.token_hash == token_hash,
                RefreshSession.used_at.is_(None),
                RefreshSession.revoked_at.is_(None),
                RefreshSession.expires_at > used_at,
            )
            .values(used_at=used_at)
            .returning(RefreshSession)
            .execution_options(synchronize_session=False)
        )
        return result.scalar_one_or_none()

    async def revoke_family(self, family_id: uuid.UUID, revoked_at: datetime) -> None:
        await self._session.execute(
            update(RefreshSession)
            .where(
                RefreshSession.family_id == family_id,
                RefreshSession.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
        )
