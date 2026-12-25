import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings
from app.core.errors import UnauthorizedError

_password_hasher = PasswordHasher()

# Verified against when a login email does not exist, so unknown-email and
# wrong-password failures take the same time and return the same error.
_DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$5MlWXuDWthEuEooz3zuunw$"
    "MkZ95SbuL510CBOlxPYzh6Rt7/gPnS6uBb7gnjx8+VI"
)

COMMON_PASSWORDS = frozenset(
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


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_dummy_password(password: str) -> None:
    verify_password(password, _DUMMY_PASSWORD_HASH)


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _password_hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def is_common_password(password: str) -> bool:
    return password.lower() in COMMON_PASSWORDS


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    role: str
    expires_at: datetime


def create_access_token(
    settings: Settings, user_id: uuid.UUID, role: str, now: datetime | None = None
) -> str:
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
        return AccessTokenClaims(
            user_id=uuid.UUID(str(payload["sub"])),
            role=str(payload["role"]),
            expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
        )
    except (jwt.InvalidTokenError, ValueError, KeyError) as error:
        raise UnauthorizedError("Access token is invalid or expired.") from error


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
