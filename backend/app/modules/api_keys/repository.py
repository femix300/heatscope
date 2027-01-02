import uuid
from datetime import datetime
from typing import Protocol

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.api_keys.models import ApiKey
from app.modules.auth.models import User

ApiKeyWithOwner = tuple[ApiKey, User]


class ApiKeyRepository(Protocol):
    async def lock_owner(self, owner_id: uuid.UUID) -> None: ...
    async def count_active(self, owner_id: uuid.UUID, now: datetime) -> int: ...
    async def create(self, api_key: ApiKey) -> ApiKey: ...
    async def list_for_owner(self, owner_id: uuid.UUID) -> list[ApiKey]: ...
    async def get_for_owner(self, key_id: uuid.UUID, owner_id: uuid.UUID) -> ApiKey | None: ...
    async def get_by_prefix(self, prefix: str) -> ApiKeyWithOwner | None: ...
    async def update(self, api_key: ApiKey) -> ApiKey: ...


class SqlAlchemyApiKeyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_owner(self, owner_id: uuid.UUID) -> None:
        # Serialises key creation per user so the active-key cap check and
        # the insert cannot interleave. Transaction-scoped, so it releases
        # on commit or rollback with no unlock to forget.
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"heatscope:api-keys:owner:{owner_id}"},
        )

    async def count_active(self, owner_id: uuid.UUID, now: datetime) -> int:
        total = await self._session.scalar(
            select(func.count())
            .select_from(ApiKey)
            .where(
                ApiKey.owner_id == owner_id,
                ApiKey.revoked_at.is_(None),
                or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
            )
        )
        return int(total or 0)

    async def create(self, api_key: ApiKey) -> ApiKey:
        self._session.add(api_key)
        await self._session.flush()
        await self._session.refresh(api_key)
        return api_key

    async def list_for_owner(self, owner_id: uuid.UUID) -> list[ApiKey]:
        # Capped at creation, so the whole set is one page by construction;
        # newest first matches the other owner listings.
        result = await self._session.execute(
            select(ApiKey)
            .where(ApiKey.owner_id == owner_id)
            .order_by(ApiKey.created_at.desc(), ApiKey.id.desc())
        )
        return list(result.scalars().all())

    async def get_for_owner(self, key_id: uuid.UUID, owner_id: uuid.UUID) -> ApiKey | None:
        result = await self._session.execute(
            select(ApiKey).where(ApiKey.id == key_id, ApiKey.owner_id == owner_id)
        )
        return result.scalar_one_or_none()

    async def get_by_prefix(self, prefix: str) -> ApiKeyWithOwner | None:
        result = await self._session.execute(
            select(ApiKey, User)
            .join(User, User.id == ApiKey.owner_id)
            .where(ApiKey.prefix == prefix)
        )
        row = result.one_or_none()
        return (row[0], row[1]) if row is not None else None

    async def update(self, api_key: ApiKey) -> ApiKey:
        await self._session.flush()
        await self._session.refresh(api_key)
        return api_key
