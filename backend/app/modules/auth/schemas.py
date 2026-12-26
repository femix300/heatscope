import uuid
from typing import Annotated

from pydantic import ConfigDict, EmailStr, Field, field_validator

from app.core.config import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH
from app.core.schemas import CamelModel, RequestModel, UtcDatetime


class RegisterRequest(RequestModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "email": "ada@example.com",
                    "password": "correct horse battery staple",
                    "displayName": "Ada Lovelace",
                }
            ]
        }
    )

    email: Annotated[
        EmailStr,
        Field(description="Normalised to lowercase for storage and lookup."),
    ]
    password: Annotated[
        str,
        Field(
            min_length=PASSWORD_MIN_LENGTH,
            max_length=PASSWORD_MAX_LENGTH,
            description=(f"At least {PASSWORD_MIN_LENGTH} characters and not a common password."),
        ),
    ]
    display_name: (
        Annotated[
            str,
            Field(min_length=1, max_length=120, description="Trimmed; must not be blank."),
        ]
        | None
    ) = None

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


class LoginRequest(RequestModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"email": "ada@example.com", "password": "correct horse battery staple"}]
        }
    )

    email: Annotated[
        EmailStr,
        Field(description="Normalised to lowercase before lookup."),
    ]
    password: Annotated[str, Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)]

    @field_validator("email", mode="before")
    @classmethod
    def normalise_email(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class UserResponse(CamelModel):
    id: Annotated[uuid.UUID, Field(examples=["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"])]
    email: Annotated[str, Field(examples=["ada@example.com"])]
    display_name: Annotated[str | None, Field(examples=["Ada Lovelace"])]
    role: Annotated[
        str,
        Field(description="user or admin; tolerate unknown future values.", examples=["user"]),
    ]
    created_at: Annotated[UtcDatetime, Field(examples=["2026-12-24T18:30:00Z"])]
    updated_at: Annotated[UtcDatetime, Field(examples=["2026-12-24T18:30:00Z"])]


class AuthResponse(CamelModel):
    access_token: Annotated[
        str,
        Field(
            description="JWT sent as Authorization: Bearer <token>. Held in memory only.",
            examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.example"],
        ),
    ]
    token_type: Annotated[str, Field(examples=["bearer"])] = "bearer"
    expires_in_seconds: Annotated[
        int,
        Field(description="Access token lifetime in seconds.", examples=[900]),
    ]
    user: UserResponse


class LogoutResponse(CamelModel):
    message: Annotated[
        str,
        Field(
            description="Confirmation the session was revoked and the cookie cleared.",
            examples=["Logged out successfully."],
        ),
    ]
