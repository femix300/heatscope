import uuid
from typing import Annotated, Any

from pydantic import Field, field_validator, model_validator

from app.core.schemas import CamelModel, UtcDatetime


class AreaCreate(CamelModel):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    geometry: dict[str, Any]

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("name must not be blank")
        return trimmed


class AreaUpdate(CamelModel):
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    geometry: dict[str, Any] | None = None

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("name must not be blank")
        return trimmed

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "AreaUpdate":
        if self.name is None and self.geometry is None:
            raise ValueError("Provide at least one field to update.")
        return self


class AreaResponse(CamelModel):
    id: uuid.UUID
    name: str
    geometry: dict[str, Any]
    area_km2: float
    created_at: UtcDatetime
    updated_at: UtcDatetime
