import asyncio
import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from argon2 import Type, extract_parameters

from app.core import security
from app.core.config import Settings
from app.core.errors import RateLimitedError, UnauthorizedError


async def test_password_hash_round_trip() -> None:
    hasher = security.BoundedPasswordHasher()
    hashed = await hasher.hash_password("correct-horse-battery")
    assert hashed.startswith("$argon2id$")
    assert await hasher.verify_password("correct-horse-battery", hashed)
    assert not await hasher.verify_password("wrong-password", hashed)
    assert not await hasher.verify_password("correct-horse-battery", "not-a-hash")


async def test_argon2_parameters_are_pinned_and_dummy_hash_matches() -> None:
    hasher = security.BoundedPasswordHasher()
    hashed = await hasher.hash_password("correct-horse-battery")
    for encoded in (hashed, security.DUMMY_PASSWORD_HASH):
        parameters = extract_parameters(encoded)
        assert parameters.type is Type.ID
        assert parameters.time_cost == security.ARGON2_TIME_COST
        assert parameters.memory_cost == security.ARGON2_MEMORY_COST_KIB
        assert parameters.parallelism == security.ARGON2_PARALLELISM
        assert parameters.hash_len == security.ARGON2_HASH_LENGTH
        assert parameters.salt_len == security.ARGON2_SALT_LENGTH
    # The timing guard only works if the dummy verify costs the same as a real one.
    assert not hasher.password_needs_rehash(security.DUMMY_PASSWORD_HASH)


async def test_hashing_runs_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    hashing_threads: list[int] = []

    def record_thread(password: str) -> str:
        hashing_threads.append(threading.get_ident())
        return "hashed"

    monkeypatch.setattr(security, "_hash_password", record_thread)
    result = await security.BoundedPasswordHasher(max_concurrent=1).hash_password("password")
    assert result == "hashed"
    assert hashing_threads and hashing_threads[0] != threading.get_ident()


async def test_hashing_sheds_load_when_all_slots_are_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entered = threading.Event()
    release = threading.Event()

    def blocking_hash(password: str) -> str:
        entered.set()
        release.wait(timeout=5)
        return "hashed"

    monkeypatch.setattr(security, "_hash_password", blocking_hash)
    hasher = security.BoundedPasswordHasher(max_concurrent=1)
    first = asyncio.create_task(hasher.hash_password("password"))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        with pytest.raises(RateLimitedError) as shed:
            await hasher.hash_password("password")
        assert shed.value.http_status == 429
        assert shed.value.retry_after_seconds == 1
    finally:
        release.set()
    assert await first == "hashed"
    # The slot is returned once the in-flight hash finishes.
    assert await hasher.hash_password("password") == "hashed"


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


@pytest.mark.parametrize(
    "password",
    [
        "password12345",
        "Password123456",
        "password12345!",
        "p@ssw0rd12345",
        "P@55w0rd!2024",
        "sunshine2024!",
        "qwertyuiop123",
        "letmein12345",
        "iloveyou1234",
        "123456789012",
        "football1234",
    ],
)
def test_common_passwords_and_variants_are_denylisted(password: str) -> None:
    assert security.is_common_password(password)


@pytest.mark.parametrize(
    "password",
    [
        "correct-horse-battery",
        "Tr0ub4dor&3-horse",
        "lagos-rainy-season-9",
        "ada-correct-horse-9",
    ],
)
def test_uncommon_passwords_pass_the_denylist(password: str) -> None:
    assert not security.is_common_password(password)


def test_denylist_rejects_containment_of_email_name_and_product() -> None:
    assert security.is_common_password("peter-horse-battery-9", email="peter.ajimoti@example.com")
    assert security.is_common_password("ajimoti-horse-battery", email="peter.ajimoti@example.com")
    assert security.is_common_password("lovelace-horse-99", display_name="Ada Lovelace")
    assert security.is_common_password("heatscope-2024-x")
    # Separators between letters do not evade the containment check.
    assert security.is_common_password("heat-scope-2024-x")
    # Short name parts are not rejected on: "ada" sits inside too many
    # unrelated passwords to be a useful signal.
    assert not security.is_common_password(
        "ada-correct-horse-9", email="ada@example.com", display_name="Ada Lovelace"
    )


async def test_nfkc_equivalent_passwords_hash_and_verify_the_same() -> None:
    hasher = security.BoundedPasswordHasher()
    # Full-width spelling of the same password; NFKC folds it to ASCII.
    full_width = "\uff43\uff4f\uff52\uff52\uff45\uff43\uff54-horse-battery"
    hashed = await hasher.hash_password(full_width)
    assert await hasher.verify_password("correct-horse-battery", hashed)
    assert await hasher.verify_password(full_width, hashed)
    # The denylist sees through compatibility characters too.
    assert security.is_common_password("\uff50\uff41\uff53\uff53\uff57\uff4f\uff52\uff4412345")


def test_unknown_role_claim_is_rejected(settings: Settings) -> None:
    with pytest.raises(ValueError, match="unknown role"):
        security.create_access_token(settings, uuid.uuid4(), "superuser")
    # A token minted elsewhere with an unknown role does not decode, even
    # with a valid signature; known roles round-trip.
    import jwt as pyjwt

    now = datetime.now(UTC)
    forged = pyjwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "role": "superuser",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
        },
        settings.jwt_secret_key,
        algorithm="HS256",
    )
    with pytest.raises(UnauthorizedError):
        security.decode_access_token(settings, forged)
    admin = security.create_access_token(settings, uuid.uuid4(), "admin")
    assert security.decode_access_token(settings, admin).role == "admin"
