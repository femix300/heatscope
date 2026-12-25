import asyncio
import contextlib
import hashlib
import re
import secrets
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import ParamSpec, Protocol, TypeVar

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings
from app.core.errors import RateLimitedError, UnauthorizedError

# Pinned in code, not config, so a deployment cannot weaken them and a library
# upgrade cannot change them silently. Raising them later is safe: parameters
# are encoded in each hash and login rehashes transparently.
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST_KIB = 65536
ARGON2_PARALLELISM = 4
ARGON2_HASH_LENGTH = 32
ARGON2_SALT_LENGTH = 16

# Each hash holds ARGON2_MEMORY_COST_KIB of memory for its duration, so
# concurrency is bounded by memory as much as by CPU.
MAX_CONCURRENT_PASSWORD_HASHES = 4

_password_hasher = PasswordHasher(
    time_cost=ARGON2_TIME_COST,
    memory_cost=ARGON2_MEMORY_COST_KIB,
    parallelism=ARGON2_PARALLELISM,
    hash_len=ARGON2_HASH_LENGTH,
    salt_len=ARGON2_SALT_LENGTH,
    type=Type.ID,
)

# Verified against when a login email does not exist, so unknown-email and
# wrong-password failures take the same time and return the same error. Its
# encoded parameters must match the pinned ones above or the timing differs.
DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$5MlWXuDWthEuEooz3zuunw$"
    "MkZ95SbuL510CBOlxPYzh6Rt7/gPnS6uBb7gnjx8+VI"
)

# Vendored top-password corpus (see the header of common_passwords.txt for
# source and licence). Loaded lazily on first registration so importing this
# module stays cheap, and never fetched at runtime.
_COMMON_PASSWORDS_PATH = Path(__file__).with_name("common_passwords.txt")

# The extra entries are long forms the corpus only holds in short form; the
# suffix-stripping check below already catches most of them, these stay as
# belt and braces for exact matches.
_EXTRA_COMMON_PASSWORDS = frozenset(
    {
        "123456789012",
        "123456789123",
        "111111111111",
        "password1234",
        "password123456",
        "qwertyuiop123",
        "qwerty123456",
        "letmein12345",
        "admin1234567",
        "welcome12345",
        "football1234",
        "baseball1234",
        "sunshine1234",
        "princess1234",
        "iloveyou1234",
        "charlie12345",
        "superman1234",
        "trustno12345",
        "starwars1234",
        "whatever1234",
        "freedom12345",
        "computer1234",
        "internet1234",
        "samsung12345",
        "killer123456",
        "hunter123456",
        "charlie123456",
        "aa1234567890",
        "donald123456",
        "passwordpassword",
        "1234567890ab",
        "098765432109",
        "876543210987",
    }
)

_LEET_TRANSLATION = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"}
)
_TRAILING_SUFFIX = re.compile(r"[0-9\W_]+$")
_NON_ALPHANUMERIC = re.compile(r"[^a-z0-9]+")

# Mirrors the users.role check constraint. The role claim is validated
# against this set on decode but never trusted for authorization: the
# current user is always reloaded from the database.
KNOWN_ROLES = frozenset({"user", "admin"})


def normalise_password(password: str) -> str:
    """NFKC-normalise a password before hashing, verifying, and checking.

    Without this, visually identical passwords with different compatibility
    characters (full-width letters, ligatures) hash differently and the
    denylist can be bypassed with them. Applied in the hash and verify
    helpers below so register and login cannot drift apart.
    """
    return unicodedata.normalize("NFKC", password)


def _denylist_form(value: str) -> str:
    return normalise_password(value).strip().casefold()


def _leet_form(value: str) -> str:
    return value.translate(_LEET_TRANSLATION)


@lru_cache(maxsize=1)
def _common_passwords() -> frozenset[str]:
    entries = {
        _denylist_form(line)
        for line in _COMMON_PASSWORDS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }
    entries |= _EXTRA_COMMON_PASSWORDS
    # Leet-decoded forms too, so "p@ssw0rd" in the corpus also blocks the
    # plain spelling and vice versa.
    return frozenset(entries | {_leet_form(entry) for entry in entries})


def _password_variants(password: str) -> set[str]:
    """Spellings of a candidate that must all miss the corpus.

    People pad a common password with trailing digits or punctuation and
    swap in leet characters; checking only the exact string lets
    "Password12345!" through, so each undoing is checked as well.
    """
    base = _denylist_form(password)
    variants = {base, _leet_form(base)}
    for variant in list(variants):
        stripped = _TRAILING_SUFFIX.sub("", variant)
        variants.add(stripped)
        variants.add(_leet_form(stripped))
    return variants


def _containment_tokens(email: str | None, display_name: str | None) -> set[str]:
    tokens = {"heatscope"}
    candidates: list[str] = []
    if email:
        candidates.append(email.partition("@")[0])
    if display_name:
        candidates.append(display_name)
    for candidate in candidates:
        folded = _denylist_form(candidate)
        candidates_parts = _NON_ALPHANUMERIC.split(folded)
        candidates_parts.append(_NON_ALPHANUMERIC.sub("", folded))
        # Short parts ("ada", "al") appear inside unrelated passwords too
        # often to reject on; four characters is the false-positive guard.
        tokens.update(part for part in candidates_parts if len(part) >= 4)
    return tokens


def is_common_password(
    password: str, *, email: str | None = None, display_name: str | None = None
) -> bool:
    """True when a candidate password is denylisted.

    Corpus match on any normalised variant, or containment of the email
    local-part, a display-name part, or "heatscope" (checked on the
    alphanumeric-compacted form too, so separators do not evade it).
    """
    variants = _password_variants(password)
    if variants & _common_passwords():
        return True
    compacted = {_NON_ALPHANUMERIC.sub("", variant) for variant in variants}
    return any(
        token in variant or token in compact
        for token in _containment_tokens(email, display_name)
        for variant in variants
        for compact in compacted
    )


def hash_email(email: str) -> str:
    """SHA-256 of the normalised email, for logs and rate-limit keys."""
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def _hash_password(password: str) -> str:
    return _password_hasher.hash(normalise_password(password))


def _verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, normalise_password(password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _verify_dummy_password(password: str) -> None:
    _verify_password(password, DUMMY_PASSWORD_HASH)


class PasswordHashing(Protocol):
    async def hash_password(self, password: str) -> str: ...
    async def verify_password(self, password: str, password_hash: str) -> bool: ...
    async def verify_dummy_password(self, password: str) -> None: ...
    def password_needs_rehash(self, password_hash: str) -> bool: ...


_P = ParamSpec("_P")
_T = TypeVar("_T")


class BoundedPasswordHasher:
    """Argon2 in worker threads, at most max_concurrent at a time.

    Hashing is hundreds of milliseconds of CPU; on the event loop it stalls
    every other request in the worker, health checks included. Excess work is
    shed with 429 rather than queued, so a login flood cannot build an
    unbounded backlog of memory-hard hashes.
    """

    def __init__(self, max_concurrent: int = MAX_CONCURRENT_PASSWORD_HASHES) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be at least 1")
        self._semaphore = asyncio.Semaphore(max_concurrent)

    async def hash_password(self, password: str) -> str:
        return await self._run(_hash_password, password)

    async def verify_password(self, password: str, password_hash: str) -> bool:
        return await self._run(_verify_password, password, password_hash)

    async def verify_dummy_password(self, password: str) -> None:
        await self._run(_verify_dummy_password, password)

    def password_needs_rehash(self, password_hash: str) -> bool:
        # Parses the encoded parameters only; no hashing, so no thread needed.
        try:
            return _password_hasher.check_needs_rehash(password_hash)
        except InvalidHashError:
            return True

    async def _run(self, function: Callable[_P, _T], *args: _P.args, **kwargs: _P.kwargs) -> _T:
        # Acquire only when a slot is free: that path does not suspend, so the
        # check and the acquire are atomic and no waiter queue ever forms.
        if self._semaphore.locked():
            raise RateLimitedError(retry_after_seconds=1)
        await self._semaphore.acquire()
        task = asyncio.ensure_future(asyncio.to_thread(function, *args, **kwargs))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # The thread cannot be cancelled; hold the slot until it finishes
            # so cancelled requests cannot bypass the concurrency bound.
            with contextlib.suppress(Exception):
                await asyncio.shield(task)
            raise
        finally:
            self._semaphore.release()


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    role: str
    expires_at: datetime


def create_access_token(
    settings: Settings, user_id: uuid.UUID, role: str, now: datetime | None = None
) -> str:
    if role not in KNOWN_ROLES:
        raise ValueError(f"unknown role: {role}")
    issued_at = now or datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": issued_at,
        "exp": issued_at + timedelta(minutes=settings.access_token_expire_minutes),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(settings: Settings, token: str) -> AccessTokenClaims:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "role", "iat", "exp", "iss", "aud"]},
        )
        role = str(payload["role"])
        if role not in KNOWN_ROLES:
            raise UnauthorizedError("Access token is invalid or expired.")
        return AccessTokenClaims(
            user_id=uuid.UUID(str(payload["sub"])),
            role=role,
            expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
        )
    except (jwt.InvalidTokenError, ValueError, KeyError) as error:
        raise UnauthorizedError("Access token is invalid or expired.") from error


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
