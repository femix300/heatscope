import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.core.errors import (
    LimitExceededError,
    NotFoundError,
    UnauthorizedError,
    ValidationAppError,
)
from app.modules.api_keys.schemas import ApiKeyCreate
from app.modules.api_keys.service import ApiKeyConfig, ApiKeyService
from app.modules.auth.models import User
from tests.unit.fakes import FakeApiKeyRepository, FakeUnitOfWork


class Harness:
    def __init__(self, max_active: int = 10) -> None:
        self.owner = uuid.uuid4()
        self.other = uuid.uuid4()
        self.now = datetime(2027, 1, 2, 12, tzinfo=UTC)
        self.users = {
            self.owner: User(
                id=self.owner,
                email="owner@example.com",
                password_hash="unused",
                is_active=True,
            ),
            self.other: User(
                id=self.other,
                email="other@example.com",
                password_hash="unused",
                is_active=True,
            ),
        }
        self.repository = FakeApiKeyRepository(self.users)
        self.uow = FakeUnitOfWork()
        self.service = ApiKeyService(
            api_keys=self.repository,
            unit_of_work=self.uow,
            config=ApiKeyConfig(max_active_per_user=max_active),
            clock=lambda: self.now,
        )


async def test_create_shows_raw_key_once_and_stores_only_its_hash() -> None:
    harness = Harness()
    created = await harness.service.create_key(
        harness.owner, name="Nightly export", expires_in_days=90
    )

    assert re.fullmatch(r"hs_live_[A-Za-z0-9_-]{12}_[A-Za-z0-9_-]{43}", created.raw_key)
    assert created.raw_key.startswith(f"hs_live_{created.key.prefix}_")
    assert created.key.expires_at == harness.now + timedelta(days=90)
    assert created.key.is_active is True

    stored = harness.repository.keys[created.key.id]
    assert stored.key_hash == hashlib.sha256(created.raw_key.encode()).hexdigest()
    assert created.raw_key not in (stored.key_hash, stored.prefix, stored.name)

    listed = await harness.service.list_keys(harness.owner)
    assert [key.id for key in listed] == [created.key.id]
    # The listing result carries neither the raw key nor its hash.
    assert not hasattr(listed[0], "raw_key")
    assert not hasattr(listed[0], "key_hash")
    assert await harness.service.list_keys(harness.other) == []


async def test_create_without_expiry_never_expires() -> None:
    harness = Harness()
    created = await harness.service.create_key(harness.owner, name="Script", expires_in_days=None)
    assert created.key.expires_at is None
    harness.now += timedelta(days=3650)
    assert (await harness.service.list_keys(harness.owner))[0].is_active is True
    assert (await harness.service.authenticate(created.raw_key)).id == harness.owner


async def test_active_cap_counts_only_active_keys() -> None:
    harness = Harness(max_active=2)
    first = await harness.service.create_key(harness.owner, name="One", expires_in_days=None)
    await harness.service.create_key(harness.owner, name="Two", expires_in_days=1)
    with pytest.raises(LimitExceededError):
        await harness.service.create_key(harness.owner, name="Three", expires_in_days=None)

    # Another user's cap is independent.
    await harness.service.create_key(harness.other, name="Other", expires_in_days=None)

    # Revoking frees a slot; so does expiry.
    await harness.service.revoke_key(harness.owner, first.key.id)
    await harness.service.create_key(harness.owner, name="Three", expires_in_days=None)
    with pytest.raises(LimitExceededError):
        await harness.service.create_key(harness.owner, name="Four", expires_in_days=None)
    harness.now += timedelta(days=2)
    await harness.service.create_key(harness.owner, name="Four", expires_in_days=None)


async def test_revoke_is_owner_scoped_and_idempotent() -> None:
    harness = Harness()
    created = await harness.service.create_key(harness.owner, name="Script", expires_in_days=None)

    with pytest.raises(NotFoundError):
        await harness.service.revoke_key(harness.other, created.key.id)
    with pytest.raises(NotFoundError):
        await harness.service.revoke_key(harness.owner, uuid.uuid4())

    await harness.service.revoke_key(harness.owner, created.key.id)
    revoked_at = harness.repository.keys[created.key.id].revoked_at
    assert revoked_at == harness.now

    harness.now += timedelta(hours=1)
    await harness.service.revoke_key(harness.owner, created.key.id)
    assert harness.repository.keys[created.key.id].revoked_at == revoked_at
    listed = await harness.service.list_keys(harness.owner)
    assert listed[0].is_active is False
    assert listed[0].revoked_at == revoked_at


async def test_expiry_validation_in_service_and_schema() -> None:
    harness = Harness()
    for days in (0, 366, -1):
        with pytest.raises(ValidationAppError):
            await harness.service.create_key(harness.owner, name="Script", expires_in_days=days)
        with pytest.raises(ValidationError):
            ApiKeyCreate.model_validate({"name": "Script", "expiresInDays": days})
    with pytest.raises(ValidationError):
        ApiKeyCreate.model_validate({"name": "Script", "expiresInDays": None})
    with pytest.raises(ValidationError):
        ApiKeyCreate.model_validate({"name": "Script", "expiresInDays": "90"})
    assert ApiKeyCreate.model_validate({"name": "Script"}).expires_in_days is None
    assert (
        ApiKeyCreate.model_validate({"name": "Script", "expiresInDays": 365}).expires_in_days == 365
    )


def test_name_validation_trims_and_rejects_control_characters() -> None:
    assert ApiKeyCreate.model_validate({"name": "  Script  "}).name == "Script"
    for name in ("", "   ", "x" * 121, "bad\x01name", "bad\nname"):
        with pytest.raises(ValidationError):
            ApiKeyCreate.model_validate({"name": name})
    # Surrounding whitespace does not count against the stored length.
    assert ApiKeyCreate.model_validate({"name": f"  {'x' * 120}  "}).name == "x" * 120


async def test_authenticate_valid_key_updates_last_used_throttled() -> None:
    harness = Harness()
    created = await harness.service.create_key(harness.owner, name="Script", expires_in_days=None)

    user = await harness.service.authenticate(created.raw_key)
    assert user.id == harness.owner
    stored = harness.repository.keys[created.key.id]
    assert stored.last_used_at == harness.now
    commits = harness.uow.commits

    harness.now += timedelta(seconds=30)
    await harness.service.authenticate(created.raw_key)
    assert stored.last_used_at == harness.now - timedelta(seconds=30)
    assert harness.uow.commits == commits

    harness.now += timedelta(seconds=31)
    await harness.service.authenticate(created.raw_key)
    assert stored.last_used_at == harness.now


async def test_authenticate_rejects_malformed_wrong_and_unknown_keys() -> None:
    harness = Harness()
    created = await harness.service.create_key(harness.owner, name="Script", expires_in_days=None)
    prefix = created.key.prefix

    malformed = [
        "",
        "not-a-key",
        f"hs_live_{prefix}",
        f"hs_live_{prefix}_short",
        f"hs_test_{prefix}_{'a' * 43}",
        f"hs_live_{'!' * 12}_{'a' * 43}",
    ]
    for raw in malformed:
        with pytest.raises(UnauthorizedError):
            await harness.service.authenticate(raw)

    # Right prefix, wrong secret.
    with pytest.raises(UnauthorizedError):
        await harness.service.authenticate(f"hs_live_{prefix}_{'a' * 43}")
    # Unknown prefix.
    with pytest.raises(UnauthorizedError):
        await harness.service.authenticate(f"hs_live_{'b' * 12}_{'a' * 43}")


async def test_authenticate_rejects_revoked_expired_and_inactive_owner() -> None:
    harness = Harness()
    revoked = await harness.service.create_key(harness.owner, name="Revoked", expires_in_days=None)
    await harness.service.revoke_key(harness.owner, revoked.key.id)
    with pytest.raises(UnauthorizedError):
        await harness.service.authenticate(revoked.raw_key)

    expiring = await harness.service.create_key(harness.owner, name="Expiring", expires_in_days=1)
    harness.now += timedelta(days=1)
    with pytest.raises(UnauthorizedError):
        await harness.service.authenticate(expiring.raw_key)
    listed = {key.name: key for key in await harness.service.list_keys(harness.owner)}
    assert listed["Expiring"].is_active is False

    harness.now -= timedelta(days=1)
    live = await harness.service.create_key(harness.owner, name="Live", expires_in_days=None)
    harness.users[harness.owner].is_active = False
    with pytest.raises(UnauthorizedError):
        await harness.service.authenticate(live.raw_key)
