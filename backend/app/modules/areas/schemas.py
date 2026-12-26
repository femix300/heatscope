import uuid
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field, WithJsonSchema, field_validator, model_validator

from app.core.schemas import CamelModel, RequestModel, UtcDatetime
from app.geospatial.geometry import PolygonGeometry

AreaSort = Literal["createdAt", "-createdAt", "name", "-name"]

# The request geometry stays a raw dict so validate_polygon remains the one
# place geometry is judged and every geometry failure keeps the
# INVALID_GEOMETRY code; typing it as a model here would turn extra members,
# a wrong type, or string coordinates into generic validation errors (or
# coerce them). The inline schema still gives clients the typed Polygon;
# a bare $ref cannot be used because Pydantic resolves references while
# generating definitions and the component is not registered yet.
GeometryInput = Annotated[
    dict[str, Any],
    WithJsonSchema(PolygonGeometry.model_json_schema(by_alias=True)),
]

_GEOMETRY_EXAMPLE: dict[str, Any] = {
    "type": "Polygon",
    "coordinates": [
        [
            [3.385, 6.445],
            [3.395, 6.445],
            [3.395, 6.455],
            [3.385, 6.455],
            [3.385, 6.445],
        ]
    ],
}


def _clean_name(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise ValueError("name must not be blank")
    if any(ord(character) < 32 or ord(character) == 127 for character in trimmed):
        raise ValueError("name must not contain control characters")
    return trimmed


class AreaCreate(RequestModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"name": "Ikeja study area", "geometry": _GEOMETRY_EXAMPLE}]
        }
    )

    name: Annotated[
        str,
        Field(
            min_length=1,
            max_length=120,
            description="Trimmed; must not be blank or contain control characters.",
            examples=["Ikeja study area"],
        ),
    ]
    geometry: GeometryInput

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        return _clean_name(value)


class AreaUpdate(RequestModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"name": "Ikeja study area, expanded"}]}
    )

    name: (
        Annotated[
            str,
            Field(
                min_length=1,
                max_length=120,
                description="Trimmed; must not be blank or contain control characters.",
                examples=["Ikeja study area, expanded"],
            ),
        ]
        | None
    ) = None
    geometry: GeometryInput | None = None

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
    id: Annotated[uuid.UUID, Field(examples=["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"])]
    name: Annotated[str, Field(examples=["Ikeja study area"])]
    geometry: PolygonGeometry
    area_km2: Annotated[
        float,
        Field(
            description="Geodesic area in square kilometres.",
            examples=[1.2345],
        ),
    ]
    created_at: Annotated[UtcDatetime, Field(examples=["2026-12-24T18:30:00Z"])]
    updated_at: Annotated[UtcDatetime, Field(examples=["2026-12-24T18:30:00Z"])]


class AreaDeleteResponse(CamelModel):
    message: Annotated[
        str,
        Field(
            description="Confirmation the area was deleted.",
            examples=["Area deleted successfully."],
        ),
    ]
