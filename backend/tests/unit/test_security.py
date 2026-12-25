import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core import security
from app.core.config import Settings
from app.core.errors import UnauthorizedError


def test_password_hash_round_trip() -> None:
    hashed = security.hash_password("correct-horse-battery")
    assert hashed.startswith("$argon2id$")
    assert security.verify_password("correct-horse-battery", hashed)
    assert not security.verify_password("wrong-password", hashed)
    assert not security.verify_password("correct-horse-battery", "not-a-hash")


def test_access_token_round_trip(settings: Settings) -> None:
    user_id = uuid.uuid4()
    token = security.create_access_token(settings, user_id, "user")
    claims = security.decode_access_token(settings, token)
    assert claims.user_id == user_id
    assert claims.role == "user"


def test_expired_access_token_is_rejected(settings: Settings) -> None:
    issued = datetime.now(UTC) - timedelta(minutes=16)
    token = security.create_access_token(settings, uuid.uuid4(), "user", now=issued)
    with pytest.raises(UnauthorizedError):
        security.decode_access_token(settings, token)


def test_tampered_access_token_is_rejected(settings: Settings) -> None:
    token = security.create_access_token(settings, uuid.uuid4(), "user")
    with pytest.raises(UnauthorizedError):
        security.decode_access_token(settings, token + "x")


def test_refresh_token_hash_is_stable_and_not_the_token() -> None:
    token = security.generate_refresh_token()
    assert security.hash_refresh_token(token) == security.hash_refresh_token(token)
    assert token not in security.hash_refresh_token(token)
