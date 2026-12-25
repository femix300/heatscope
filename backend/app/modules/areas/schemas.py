import uuid
from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator

from app.core.schemas import CamelModel, UtcDatetime


def _clean_name(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("name must not be blank")
    if any(ord(character) < 32 or ord(character) == 127 for character in trimmed):
        raise ValueError("name must not contain control characters")
    return trimmed


class AreaCreate(CamelModel):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    geometry: dict[str, Any]

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return _clean_name(value)


class AreaUpdate(CamelModel):
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    geometry: dict[str, Any] | None = None

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_name(value)

    @model_validator(mode="after")
    def reject_explicit_nulls_and_empty_patch(self) -> "AreaUpdate":
        # An explicit null is not a request to clear a field; without this it
        # would be silently ignored when the other field is present.
        for field_name in self.model_fields_set:
            if getattr(self, field_name) is None:
                raise ValueError(f"{field_name} must not be null")
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update.")
        return self


class AreaResponse(CamelModel):
    id: uuid.UUID
    name: str
    geometry: dict[str, Any]
    area_km2: float
    created_at: UtcDatetime
    updated_at: UtcDatetime
