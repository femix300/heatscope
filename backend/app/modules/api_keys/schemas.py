import uuid
from typing import Annotated

from pydantic import ConfigDict, Field, StrictInt, field_validator, model_validator

from app.core.schemas import CamelModel, RequestModel, UtcDatetime

_KEY_NAME_EXAMPLE = "Nightly export script"


def _clean_name(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("name must not be blank")
    if len(trimmed) > 120:
        raise ValueError("name must be at most 120 characters after trimming")
    if any(ord(character) < 32 or ord(character) == 127 for character in trimmed):
        raise ValueError("name must not contain control characters")
    return trimmed


class ApiKeyCreate(RequestModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"name": _KEY_NAME_EXAMPLE, "expiresInDays": 90}]}
    )

    name: Annotated[
        str,
        Field(
            min_length=1,
            max_length=120,
            description="Trimmed; must not be blank or contain control characters.",
            examples=[_KEY_NAME_EXAMPLE],
        ),
    ]
    expires_in_days: Annotated[
        StrictInt | None,
        Field(
            default=None,
            ge=1,
            le=365,
            description=(
                "Days from creation until the key stops authenticating. "
                "Omitted means the key does not expire."
            ),
            examples=[90],
        ),
    ]

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        # Trim before the length check so surrounding whitespace cannot
        # reject a name that fits once stored.
        return _clean_name(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def reject_explicit_null_expiry(self) -> "ApiKeyCreate":
        # Omitted means no expiry; explicit null is a client bug, rejected
        # the same way monitoring rejects a null cooldown.
        if "expires_in_days" in self.model_fields_set and self.expires_in_days is None:
            raise ValueError("expires_in_days must not be null")
        return self


class ApiKeyCreatedResponse(CamelModel):
    id: Annotated[uuid.UUID, Field(examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"])]
    name: Annotated[str, Field(examples=[_KEY_NAME_EXAMPLE])]
    prefix: Annotated[
        str,
        Field(
            description="Public lookup segment of the key; safe to display for identification.",
            examples=["a1B2c3D4e5F6"],
        ),
    ]
    api_key: Annotated[
        str,
        Field(
            description=(
                "The raw key, shown exactly once in this response. Only its "
                "SHA-256 hash is stored, so it cannot be shown again; send "
                "it as the X-API-Key header."
            ),
            examples=["hs_live_a1B2c3D4e5F6_replace-with-the-secret-shown-once"],
        ),
    ]
    expires_at: Annotated[
        UtcDatetime | None,
        Field(description="When the key stops authenticating; null means it does not expire."),
    ]
    created_at: Annotated[UtcDatetime, Field(examples=["2027-01-02T05:43:00Z"])]


class ApiKeyResponse(CamelModel):
    id: Annotated[uuid.UUID, Field(examples=["7c9e6679-7425-40de-944b-e07fc1f90ae7"])]
    name: Annotated[str, Field(examples=[_KEY_NAME_EXAMPLE])]
    prefix: Annotated[
        str,
        Field(
            description="Public lookup segment of the key; the raw key and its hash never appear.",
            examples=["a1B2c3D4e5F6"],
        ),
    ]
    expires_at: Annotated[
        UtcDatetime | None,
        Field(description="When the key stops authenticating; null means it does not expire."),
    ]
    last_used_at: Annotated[
        UtcDatetime | None,
        Field(
            description=(
                "Last successful authentication, updated at most once a "
                "minute per key; null until first use."
            )
        ),
    ]
    revoked_at: Annotated[
        UtcDatetime | None,
        Field(description="When the key was revoked; null while it has not been."),
    ]
    created_at: Annotated[UtcDatetime, Field(examples=["2027-01-02T05:43:00Z"])]
    is_active: Annotated[
        bool,
        Field(description="True while the key is neither revoked nor expired."),
    ]


class ApiKeyDeleteResponse(CamelModel):
    message: Annotated[
        str,
        Field(
            description="Confirmation the key was revoked.",
            examples=["API key revoked successfully."],
        ),
    ]
