import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.core.errors import ConflictError, InvalidCredentialsError, UnauthorizedError
from app.modules.auth.service import AuthService
from tests.unit.fakes import (
    FakeRefreshSessionRepository,
    FakeUnitOfWork,
    FakeUserRepository,
)

PASSWORD = "correct-horse-battery"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def service(settings: Settings, clock: Clock) -> AuthService:
    return AuthService(
        users=FakeUserRepository(),
        sessions=FakeRefreshSessionRepository(),
        unit_of_work=FakeUnitOfWork(),
        settings=settings,
        clock=clock,
    )


async def test_register_then_login_returns_tokens(service: AuthService) -> None:
    user = await service.register("peter@example.com", PASSWORD, "Peter")
    result = await service.login("peter@example.com", PASSWORD)
    assert result.user.id == user.id
    assert result.access_token
    assert result.refresh_token
    assert user.password_hash != PASSWORD
    assert PASSWORD not in user.password_hash


async def test_register_duplicate_email_conflicts(service: AuthService) -> None:
    await service.register("peter@example.com", PASSWORD, None)
    with pytest.raises(ConflictError):
        await service.register("peter@example.com", PASSWORD, None)


async def test_register_common_password_is_rejected(service: AuthService) -> None:
    with pytest.raises(Exception, match="validation"):
        await service.register("peter@example.com", "password123456", None)


async def test_login_wrong_password_and_unknown_email_match(service: AuthService) -> None:
    await service.register("peter@example.com", PASSWORD, None)
    with pytest.raises(InvalidCredentialsError) as wrong:
        await service.login("peter@example.com", "wrong-password-123")
    with pytest.raises(InvalidCredentialsError) as unknown:
        await service.login("nobody@example.com", "wrong-password-123")
    assert wrong.value.code == unknown.value.code
    assert wrong.value.message == unknown.value.message


async def test_refresh_rotates_and_reuse_revokes_family(service: AuthService) -> None:
    await service.register("peter@example.com", PASSWORD, None)
    first = await service.login("peter@example.com", PASSWORD)
    second = await service.refresh(first.refresh_token)
    assert second.refresh_token != first.refresh_token
    assert second.refresh_expires_at == first.refresh_expires_at

    with pytest.raises(UnauthorizedError):
        await service.refresh(first.refresh_token)
    # The whole family is revoked, so the legitimately rotated token dies too.
    with pytest.raises(UnauthorizedError):
        await service.refresh(second.refresh_token)


async def test_logout_invalidates_refresh(service: AuthService) -> None:
    await service.register("peter@example.com", PASSWORD, None)
    result = await service.login("peter@example.com", PASSWORD)
    await service.logout(result.refresh_token)
    with pytest.raises(UnauthorizedError):
        await service.refresh(result.refresh_token)


async def test_refresh_after_absolute_expiry_is_rejected(
    service: AuthService, clock: Clock
) -> None:
    await service.register("peter@example.com", PASSWORD, None)
    result = await service.login("peter@example.com", PASSWORD)
    clock.now += timedelta(days=7, seconds=1)
    with pytest.raises(UnauthorizedError):
        await service.refresh(result.refresh_token)


async def test_refresh_without_token_is_rejected(service: AuthService) -> None:
    with pytest.raises(UnauthorizedError):
        await service.refresh(None)
    with pytest.raises(UnauthorizedError):
        await service.refresh("not-a-real-token")


async def test_concurrent_refresh_with_one_token_succeeds_once_and_revokes_family(
    service: AuthService,
) -> None:
    await service.register("peter@example.com", PASSWORD, None)
    first = await service.login("peter@example.com", PASSWORD)

    results = await asyncio.gather(
        service.refresh(first.refresh_token),
        service.refresh(first.refresh_token),
        return_exceptions=True,
    )

    successes = [result for result in results if not isinstance(result, BaseException)]
    failures = [result for result in results if isinstance(result, UnauthorizedError)]
    assert len(successes) == 1
    assert len(failures) == 1
    # The losing presentation is reuse, so even the winner's token is revoked.
    with pytest.raises(UnauthorizedError):
        await service.refresh(successes[0].refresh_token)


async def test_rotated_token_after_logout_is_not_logged_as_reuse(
    service: AuthService, caplog: pytest.LogCaptureFixture
) -> None:
    await service.register("peter@example.com", PASSWORD, None)
    first = await service.login("peter@example.com", PASSWORD)
    second = await service.refresh(first.refresh_token)
    await service.logout(second.refresh_token)

    with caplog.at_level(logging.WARNING, logger="app.auth"), pytest.raises(UnauthorizedError):
        await service.refresh(first.refresh_token)
    assert "refresh_token_reuse_detected" not in [record.getMessage() for record in caplog.records]


async def test_rotated_token_after_expiry_is_not_logged_as_reuse(
    service: AuthService, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    await service.register("peter@example.com", PASSWORD, None)
    first = await service.login("peter@example.com", PASSWORD)
    await service.refresh(first.refresh_token)
    clock.now += timedelta(days=7, seconds=1)

    with caplog.at_level(logging.WARNING, logger="app.auth"), pytest.raises(UnauthorizedError):
        await service.refresh(first.refresh_token)
    assert "refresh_token_reuse_detected" not in [record.getMessage() for record in caplog.records]


class RecordingPasswordHasher:
    def __init__(self, unit_of_work: FakeUnitOfWork) -> None:
        self._unit_of_work = unit_of_work
        self.releases_when_hashing: list[int] = []

    async def hash_password(self, password: str) -> str:
        self.releases_when_hashing.append(self._unit_of_work.releases)
        return "recorded-hash"

    async def verify_password(self, password: str, password_hash: str) -> bool:
        self.releases_when_hashing.append(self._unit_of_work.releases)
        return True

    async def verify_dummy_password(self, password: str) -> None:
        self.releases_when_hashing.append(self._unit_of_work.releases)

    def password_needs_rehash(self, password_hash: str) -> bool:
        return False


async def test_register_and_login_release_the_transaction_before_hashing(
    settings: Settings, clock: Clock
) -> None:
    unit_of_work = FakeUnitOfWork()
    hasher = RecordingPasswordHasher(unit_of_work)
    service = AuthService(
        users=FakeUserRepository(),
        sessions=FakeRefreshSessionRepository(),
        unit_of_work=unit_of_work,
        settings=settings,
        clock=clock,
        password_hasher=hasher,
    )

    await service.register("peter@example.com", PASSWORD, None)
    await service.login("peter@example.com", PASSWORD)

    # Each hash or verify ran after its read transaction was released, so no
    # pooled connection is held across Argon2.
    assert hasher.releases_when_hashing == [1, 2]


async def test_register_rejects_password_containing_email_or_name(
    service: AuthService,
) -> None:
    with pytest.raises(Exception, match="validation"):
        await service.register("peter@example.com", "peter-horse-battery-9", None)
    with pytest.raises(Exception, match="validation"):
        await service.register("ada@example.com", "lovelace-horse-99", "Ada Lovelace")


async def test_login_accepts_nfkc_equivalent_password(service: AuthService) -> None:
    await service.register(
        "peter@example.com", "\uff43\uff4f\uff52\uff52\uff45\uff43\uff54-horse-battery", None
    )
    result = await service.login("peter@example.com", PASSWORD)
    assert result.access_token


async def test_login_failures_are_logged_with_ip_and_hashed_email(
    settings: Settings, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    import hashlib

    users = FakeUserRepository()
    service = AuthService(
        users=users,
        sessions=FakeRefreshSessionRepository(),
        unit_of_work=FakeUnitOfWork(),
        settings=settings,
        clock=clock,
    )
    user = await service.register("peter@example.com", PASSWORD, None)

    with caplog.at_level(logging.WARNING, logger="app.auth"):
        with pytest.raises(InvalidCredentialsError):
            await service.login("nobody@example.com", "wrong-password-123", client_ip="1.2.3.4")
        with pytest.raises(InvalidCredentialsError):
            await service.login("peter@example.com", "wrong-password-123", client_ip="1.2.3.4")
        users.users[user.id].is_active = False
        with pytest.raises(InvalidCredentialsError):
            await service.login("peter@example.com", PASSWORD, client_ip="5.6.7.8")

    records = [r for r in caplog.records if vars(r).get("event") == "login_failed"]
    assert [vars(r)["reason"] for r in records] == [
        "unknown_email",
        "wrong_password",
        "inactive_account",
    ]
    assert vars(records[0])["client_ip"] == "1.2.3.4"
    assert vars(records[0])["email_hash"] == hashlib.sha256(b"nobody@example.com").hexdigest()
    assert vars(records[1])["user_id"] == str(user.id)
    assert "user_id" not in vars(records[0])
    # Neither the raw email nor any attempted password reaches the log.
    assert "nobody@example.com" not in caplog.text
    assert "peter@example.com" not in caplog.text
    assert "wrong-password-123" not in caplog.text
    assert PASSWORD not in caplog.text
