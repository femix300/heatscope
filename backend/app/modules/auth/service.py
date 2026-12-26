import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError

from app.core import security
from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    ErrorDetail,
    InvalidCredentialsError,
    UnauthorizedError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.db.session import UnitOfWork
from app.modules.auth.models import RefreshSession, User, UserRole
from app.modules.auth.repository import RefreshSessionRepository, UserRepository

logger = get_logger("app.auth")


@dataclass(frozen=True)
class AuthResult:
    user: User
    access_token: str
    refresh_token: str
    refresh_expires_at: datetime


class AuthService:
    def __init__(
        self,
        users: UserRepository,
        sessions: RefreshSessionRepository,
        unit_of_work: UnitOfWork,
        settings: Settings,
        clock: Callable[[], datetime] | None = None,
        password_hasher: security.PasswordHashing | None = None,
    ) -> None:
        self._users = users
        self._sessions = sessions
        self._uow = unit_of_work
        self._settings = settings
        # The app injects one shared hasher so its bound is per worker, not
        # per request; the default keeps direct construction working in tests.
        self._password_hasher = password_hasher or security.BoundedPasswordHasher()
        self._clock = clock or (lambda: datetime.now(UTC))

    async def register(self, email: str, password: str, display_name: str | None) -> User:
        # Length counts the NFKC-normalised form, which is what gets hashed.
        if len(security.normalise_password(password)) < self._settings.password_min_length:
            raise ValidationAppError(
                details=[
                    ErrorDetail(
                        field="password",
                        issue=(
                            "Password must be at least "
                            f"{self._settings.password_min_length} characters."
                        ),
                    )
                ]
            )
        if security.is_common_password(password, email=email, display_name=display_name):
            raise ValidationAppError(
                details=[ErrorDetail(field="password", issue="Password is too common.")]
            )
        if await self._users.get_by_email(email) is not None:
            raise ConflictError("An account with this email already exists.")
        # Hashing is slow; do not hold the pooled connection across it. The
        # duplicate check races a concurrent register either way and the
        # unique constraint below is what actually decides.
        await self._uow.release()
        password_hash = await self._password_hasher.hash_password(password)
        user = User(
            id=uuid.uuid4(),
            email=email,
            password_hash=password_hash,
            display_name=display_name,
            role=UserRole.USER.value,
            is_active=True,
        )
        try:
            created = await self._users.create(user)
            await self._uow.commit()
        except IntegrityError as error:
            await self._uow.rollback()
            raise ConflictError("An account with this email already exists.") from error
        logger.info(
            "user_registered",
            extra={"event": "user_registered", "user_id": str(created.id)},
        )
        return created

    async def login(self, email: str, password: str, client_ip: str | None = None) -> AuthResult:
        user = await self._users.get_by_email(email)
        # End the read transaction before verifying, so the pooled connection
        # is not held across the hash; loaded user fields stay readable.
        await self._uow.release()
        if user is None or not user.is_active:
            await self._password_hasher.verify_dummy_password(password)
            # The response stays generic, but the failure is a security
            # event: IP and hashed email, never the address or password.
            self._log_login_failed(
                email,
                reason="unknown_email" if user is None else "inactive_account",
                client_ip=client_ip,
                user_id=user.id if user is not None else None,
            )
            raise InvalidCredentialsError()
        if not await self._password_hasher.verify_password(password, user.password_hash):
            self._log_login_failed(
                email, reason="wrong_password", client_ip=client_ip, user_id=user.id
            )
            raise InvalidCredentialsError()
        if self._password_hasher.password_needs_rehash(user.password_hash):
            new_hash = await self._password_hasher.hash_password(password)
            await self._users.update_password_hash(user.id, new_hash)
        result = await self._start_session(user, family_id=uuid.uuid4())
        logger.info(
            "login_succeeded",
            extra={"event": "login_succeeded", "user_id": str(user.id)},
        )
        return result

    def _log_login_failed(
        self,
        email: str,
        *,
        reason: str,
        client_ip: str | None,
        user_id: uuid.UUID | None,
    ) -> None:
        extra: dict[str, str] = {
            "event": "login_failed",
            "reason": reason,
            "email_hash": security.hash_email(email),
        }
        if client_ip is not None:
            extra["client_ip"] = client_ip
        if user_id is not None:
            extra["user_id"] = str(user_id)
        logger.warning("login_failed", extra=extra)

    async def refresh(self, refresh_token: str | None) -> AuthResult:
        if not refresh_token:
            raise UnauthorizedError("Refresh token is missing or invalid.")
        token_hash = security.hash_refresh_token(refresh_token)
        session = await self._sessions.get_by_token_hash(token_hash)
        if session is None:
            raise UnauthorizedError("Refresh token is missing or invalid.")
        # Family id is immutable, so the unlocked read only locates the lock;
        # every state decision below happens under it.
        await self._sessions.lock_family(session.family_id)
        now = self._clock()
        session = await self._sessions.get_by_token_hash(token_hash)
        if session is None:
            raise UnauthorizedError("Refresh token is missing or invalid.")
        await self._reject_unusable(session, now)
        user = await self._users.get_by_id(session.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Refresh token is missing or invalid.")
        consumed = await self._sessions.consume(token_hash, now)
        if consumed is None:
            # A writer that bypassed the family lock won the consume; classify
            # from a fresh read rather than assuming theft.
            session = await self._sessions.get_by_token_hash(token_hash)
            if session is not None:
                await self._reject_unusable(session, now)
            raise UnauthorizedError("Refresh token is missing or invalid.")
        # Rotation keeps the family's absolute expiry from the original login.
        return await self._start_session(
            user, family_id=consumed.family_id, expires_at=consumed.expires_at
        )

    async def _reject_unusable(self, session: RefreshSession, now: datetime) -> None:
        # Revoked or expired first: re-presenting a rotated token after logout
        # or expiry is expected, not theft, and must not audit-log as reuse.
        if session.revoked_at is not None or session.expires_at <= now:
            raise UnauthorizedError("Refresh token is missing or invalid.")
        if session.used_at is not None:
            # A rotated token presented again means it was copied; kill the family.
            await self._sessions.revoke_family(session.family_id, now)
            await self._uow.commit()
            logger.warning(
                "refresh_token_reuse_detected",
                extra={
                    "event": "refresh_token_reuse_detected",
                    "user_id": str(session.user_id),
                },
            )
            raise UnauthorizedError("Refresh token is missing or invalid.")

    async def logout(self, refresh_token: str | None) -> None:
        if not refresh_token:
            return
        session = await self._sessions.get_by_token_hash(security.hash_refresh_token(refresh_token))
        if session is None:
            return
        # Same lock as refresh, so a racing rotation either commits first and
        # is revoked here, or waits and then finds the family revoked.
        await self._sessions.lock_family(session.family_id)
        await self._sessions.revoke_family(session.family_id, self._clock())
        await self._uow.commit()
        logger.info(
            "logout",
            extra={"event": "logout", "user_id": str(session.user_id)},
        )

    async def get_current_user(self, user_id: uuid.UUID) -> User:
        user = await self._users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Access token is invalid or expired.")
        return user

    async def _start_session(
        self,
        user: User,
        family_id: uuid.UUID,
        expires_at: datetime | None = None,
    ) -> AuthResult:
        now = self._clock()
        refresh_token = security.generate_refresh_token()
        session_expires_at = expires_at or now + timedelta(
            days=self._settings.refresh_token_expire_days
        )
        await self._sessions.create(
            RefreshSession(
                id=uuid.uuid4(),
                user_id=user.id,
                family_id=family_id,
                token_hash=security.hash_refresh_token(refresh_token),
                expires_at=session_expires_at,
            )
        )
        await self._uow.commit()
        return AuthResult(
            user=user,
            access_token=security.create_access_token(self._settings, user.id, user.role, now=now),
            refresh_token=refresh_token,
            refresh_expires_at=session_expires_at,
        )
