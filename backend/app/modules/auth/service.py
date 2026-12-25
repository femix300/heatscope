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
    ) -> None:
        self._users = users
        self._sessions = sessions
        self._uow = unit_of_work
        self._settings = settings
        self._clock = clock or (lambda: datetime.now(UTC))

    async def register(self, email: str, password: str, display_name: str | None) -> User:
        if len(password) < self._settings.password_min_length:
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
        if security.is_common_password(password):
            raise ValidationAppError(
                details=[ErrorDetail(field="password", issue="Password is too common.")]
            )
        if await self._users.get_by_email(email) is not None:
            raise ConflictError("An account with this email already exists.")
        user = User(
            id=uuid.uuid4(),
            email=email,
            password_hash=security.hash_password(password),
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

    async def login(self, email: str, password: str) -> AuthResult:
        user = await self._users.get_by_email(email)
        if user is None or not user.is_active:
            security.verify_dummy_password(password)
            raise InvalidCredentialsError()
        if not security.verify_password(password, user.password_hash):
            logger.warning(
                "login_failed",
                extra={"event": "login_failed", "user_id": str(user.id)},
            )
            raise InvalidCredentialsError()
        if security.password_needs_rehash(user.password_hash):
            await self._users.update_password_hash(user.id, security.hash_password(password))
        result = await self._start_session(user, family_id=uuid.uuid4())
        logger.info(
            "login_succeeded",
            extra={"event": "login_succeeded", "user_id": str(user.id)},
        )
        return result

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
