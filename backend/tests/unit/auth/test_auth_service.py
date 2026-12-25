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
