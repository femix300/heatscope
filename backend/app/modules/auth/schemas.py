import uuid
from typing import Annotated

from pydantic import EmailStr, Field, field_validator

from app.core.schemas import CamelModel, UtcDatetime


class RegisterRequest(CamelModel):
    email: EmailStr
    password: Annotated[str, Field(min_length=12, max_length=128)]
    display_name: Annotated[str, Field(min_length=1, max_length=120)] | None = None

    @field_validator("email", mode="before")
    @classmethod
    def normalise_email(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("display_name")
    @classmethod
    def trim_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("displayName must not be blank")
        return trimmed


class LoginRequest(CamelModel):
    email: EmailStr
    password: Annotated[str, Field(min_length=1, max_length=128)]

    @field_validator("email", mode="before")
    @classmethod
    def normalise_email(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class UserResponse(CamelModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    role: str
    created_at: UtcDatetime
    updated_at: UtcDatetime


class AuthResponse(CamelModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user: UserResponse
