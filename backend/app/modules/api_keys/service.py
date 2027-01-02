import hashlib
import hmac
import re
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.errors import (
    ErrorDetail,
    LimitExceededError,
    NotFoundError,
    UnauthorizedError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.db.session import UnitOfWork
from app.modules.api_keys.models import ApiKey
from app.modules.api_keys.repository import ApiKeyRepository
from app.modules.auth.models import User

logger = get_logger("app.api_keys")

# hs_live_<prefix>_<secret>: the recognisable marker lets secret scanners
# flag a leaked key, the fixed-length prefix is the public lookup segment,
# and the secret carries 32 bytes of randomness. Fixed prefix length makes
# parsing unambiguous even though urlsafe segments may contain underscores.
_RAW_KEY_PATTERN = re.compile(r"^hs_live_([A-Za-z0-9_-]{12})_([A-Za-z0-9_-]{43,})$")
_PREFIX_BYTES = 9
_SECRET_BYTES = 32
# last_used_at is for spotting stale keys, not an audit trail, so a minute
# of granularity keeps read traffic from writing on every request.
_LAST_USED_THROTTLE = timedelta(seconds=60)
_CREATE_ATTEMPTS = 3


@dataclass(frozen=True)
class ApiKeyConfig:
    max_active_per_user: int = 10

    @classmethod
    def from_settings(cls, settings: Settings) -> "ApiKeyConfig":
        return cls(max_active_per_user=settings.api_keys_max_active_per_user)


@dataclass(frozen=True)
class ApiKeyResult:
    id: uuid.UUID
    name: str
    prefix: str
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    is_active: bool


@dataclass(frozen=True)
class CreatedApiKey:
    key: ApiKeyResult
    # The only place the raw key exists after creation; the caller returns
    # it once and must not log or persist it.
    raw_key: str


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()


def _is_active(api_key: ApiKey, now: datetime) -> bool:
    if api_key.revoked_at is not None:
        return False
    return api_key.expires_at is None or api_key.expires_at > now


def _to_result(api_key: ApiKey, now: datetime) -> ApiKeyResult:
    return ApiKeyResult(
        id=api_key.id,
        name=api_key.name,
        prefix=api_key.prefix,
        expires_at=api_key.expires_at,
        last_used_at=api_key.last_used_at,
        revoked_at=api_key.revoked_at,
        created_at=api_key.created_at,
        is_active=_is_active(api_key, now),
    )


def _constraint_name(error: IntegrityError) -> str | None:
    return getattr(getattr(error.orig, "diag", None), "constraint_name", None)


class ApiKeyService:
    def __init__(
        self,
        *,
        api_keys: ApiKeyRepository,
        unit_of_work: UnitOfWork,
        config: ApiKeyConfig,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._api_keys = api_keys
        self._uow = unit_of_work
        self._config = config
        self._clock = clock or (lambda: datetime.now(UTC))

    async def create_key(
        self,
        owner_id: uuid.UUID,
        *,
        name: str,
        expires_in_days: int | None,
    ) -> CreatedApiKey:
        if expires_in_days is not None and not 1 <= expires_in_days <= 365:
            raise ValidationAppError(
                details=[
                    ErrorDetail(
                        field="expiresInDays",
                        issue="Must be between 1 and 365 days.",
                    )
                ]
            )
        now = self._clock()
        expires_at = now + timedelta(days=expires_in_days) if expires_in_days else None
        for attempt in range(_CREATE_ATTEMPTS):
            # The per-owner lock serialises the cap count and the insert, so
            # concurrent creates cannot both pass under the active-key cap.
            await self._api_keys.lock_owner(owner_id)
            active = await self._api_keys.count_active(owner_id, now)
            if active >= self._config.max_active_per_user:
                await self._uow.rollback()
                raise LimitExceededError(
                    f"You already have {active} active API keys; "
                    f"the limit is {self._config.max_active_per_user}. "
                    "Revoke a key before creating another."
                )
            prefix = secrets.token_urlsafe(_PREFIX_BYTES)
            raw_key = f"hs_live_{prefix}_{secrets.token_urlsafe(_SECRET_BYTES)}"
            try:
                created = await self._api_keys.create(
                    ApiKey(
                        id=uuid.uuid4(),
                        owner_id=owner_id,
                        name=name,
                        prefix=prefix,
                        key_hash=_hash_key(raw_key),
                        expires_at=expires_at,
                    )
                )
                await self._uow.commit()
            except IntegrityError as error:
                await self._uow.rollback()
                if (
                    _constraint_name(error) == "uq_api_keys_prefix"
                    and attempt + 1 < _CREATE_ATTEMPTS
                ):
                    # A prefix collision is vanishingly unlikely at 72 bits,
                    # but the unique index decides and a fresh prefix is
                    # cheaper than failing the request.
                    continue
                if _constraint_name(error) == "api_keys_owner_id_fkey":
                    raise UnauthorizedError() from error
                raise
            logger.info(
                "api_key_created",
                extra={
                    "event": "api_key_created",
                    "api_key_id": str(created.id),
                    "owner_id": str(owner_id),
                },
            )
            return CreatedApiKey(key=_to_result(created, now), raw_key=raw_key)
        raise AssertionError("unreachable: create attempts exhausted without an error")

    async def list_keys(self, owner_id: uuid.UUID) -> list[ApiKeyResult]:
        now = self._clock()
        keys = await self._api_keys.list_for_owner(owner_id)
        return [_to_result(api_key, now) for api_key in keys]

    async def revoke_key(self, owner_id: uuid.UUID, key_id: uuid.UUID) -> None:
        api_key = await self._api_keys.get_for_owner(key_id, owner_id)
        if api_key is None:
            # Another user's key reads as missing, exactly like areas.
            raise NotFoundError("API key was not found.")
        if api_key.revoked_at is not None:
            # Idempotent: the desired end state already holds, and a retry
            # after a lost response must not turn into an error. The first
            # revocation time stands.
            await self._uow.rollback()
            return
        api_key.revoked_at = self._clock()
        await self._api_keys.update(api_key)
        await self._uow.commit()
        logger.info(
            "api_key_revoked",
            extra={
                "event": "api_key_revoked",
                "api_key_id": str(api_key.id),
                "owner_id": str(owner_id),
            },
        )

    async def authenticate(self, raw_key: str) -> User:
        match = _RAW_KEY_PATTERN.match(raw_key.strip())
        if match is None:
            raise UnauthorizedError("API key is invalid, expired, or revoked.")
        found = await self._api_keys.get_by_prefix(match.group(1))
        if found is None:
            # Compare against a dummy hash so unknown prefixes cost the same
            # work as a wrong secret and cannot be timed apart.
            hmac.compare_digest(_hash_key(raw_key.strip()), "0" * 64)
            raise UnauthorizedError("API key is invalid, expired, or revoked.")
        api_key, owner = found
        # One generic 401 for every failure mode, so a caller cannot probe
        # which prefixes exist or whether a key was revoked versus expired.
        if not hmac.compare_digest(_hash_key(raw_key.strip()), api_key.key_hash):
            raise UnauthorizedError("API key is invalid, expired, or revoked.")
        now = self._clock()
        if not _is_active(api_key, now) or not owner.is_active:
            raise UnauthorizedError("API key is invalid, expired, or revoked.")
        # Capture owner fields before commit/rollback: rollback expires ORM
        # attributes, and the caller reads the user outside this transaction.
        detached = User(
            id=owner.id,
            email=owner.email,
            password_hash="",
            display_name=owner.display_name,
            role=owner.role,
            is_active=owner.is_active,
        )
        if api_key.last_used_at is None or now - api_key.last_used_at >= _LAST_USED_THROTTLE:
            api_key.last_used_at = now
            await self._api_keys.update(api_key)
            await self._uow.commit()
        else:
            await self._uow.rollback()
        return detached
