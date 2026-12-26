import math
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field
from pyproj import Geod
from shapely.geometry import Polygon, shape
from shapely.ops import orient
from shapely.validation import explain_validity

from app.core.errors import ErrorDetail, InvalidGeometryError
from app.core.schemas import CamelModel

_GEOD = Geod(ellps="WGS84")

Position = Annotated[
    list[float],
    Field(
        min_length=2,
        max_length=2,
        description="[longitude, latitude] in degrees, EPSG:4326.",
        examples=[[3.385, 6.445]],
    ),
]

_POLYGON_EXAMPLE: dict[str, Any] = {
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


class PolygonGeometry(CamelModel):
    """GeoJSON Polygon, longitude first. The only geometry type accepted."""

    model_config = ConfigDict(json_schema_extra={"examples": [_POLYGON_EXAMPLE]})

    type: Annotated[Literal["Polygon"], Field(description="GeoJSON geometry type.")]
    coordinates: Annotated[
        list[list[Position]],
        Field(
            description=(
                "List of linear rings; the first is the shell, the rest are holes. "
                "Each ring has at least four positions and is closed: the first and "
                "last positions match. Ring orientation is normalised in responses."
            ),
            examples=[_POLYGON_EXAMPLE["coordinates"]],
        ),
    ]


@dataclass(frozen=True)
class ValidatedPolygon:
    polygon: Polygon
    area_km2: float


def _reject(issue: str) -> InvalidGeometryError:
    return InvalidGeometryError(
        "The supplied geometry is not usable.",
        details=[ErrorDetail(field="geometry", issue=issue)],
    )


def validate_polygon(
    geojson: dict[str, Any], max_vertices: int, max_area_km2: float
) -> ValidatedPolygon:
    # A crs member naming another projection must not be silently read as
    # EPSG:4326, so only the two members we interpret are accepted.
    unexpected = sorted(set(geojson) - {"type", "coordinates"})
    if unexpected:
        raise _reject(
            "Geometry must contain only type and coordinates; "
            f"unexpected members: {', '.join(unexpected)}."
        )
    if geojson.get("type") != "Polygon":
        raise _reject("Geometry type must be Polygon.")
    coordinates = geojson.get("coordinates")
    if not isinstance(coordinates, list) or not coordinates:
        raise _reject("Polygon coordinates must be a non-empty list of rings.")

    # Count before scanning positions so an oversized payload is rejected
    # without walking every position in it. The cap is total across rings.
    vertex_count = 0
    for ring in coordinates:
        if not isinstance(ring, list) or len(ring) < 4:
            raise _reject("Each ring must contain at least four positions.")
        vertex_count += len(ring) - 1
        if vertex_count > max_vertices:
            raise _reject(
                f"Polygon has more than {max_vertices} vertices; the limit is {max_vertices}."
            )

    for ring in coordinates:
        previous_longitude: float | None = None
        for position in ring:
            if (
                not isinstance(position, list)
                or len(position) != 2
                or not all(
                    isinstance(value, int | float) and not isinstance(value, bool)
                    for value in position
                )
            ):
                raise _reject("Each position must be a [longitude, latitude] pair.")
            longitude, latitude = position
            if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
                raise _reject(
                    "Coordinates must be within longitude -180 to 180 and latitude -90 to 90."
                )
            # Storage is a single Polygon, which cannot represent a geometry
            # split at the antimeridian; an edge jumping over it would span
            # the world in planar operations.
            if previous_longitude is not None and abs(longitude - previous_longitude) > 180:
                raise _reject("Polygon edges must not cross the antimeridian.")
            previous_longitude = longitude
        if ring[0] != ring[-1]:
            raise _reject("Each ring must be closed: first and last positions must match.")

    try:
        geometry = shape(geojson)
    except Exception as error:
        raise _reject("Polygon coordinates could not be parsed.") from error
    if not isinstance(geometry, Polygon) or geometry.is_empty:
        raise _reject("Polygon must not be empty.")
    if not geometry.is_valid:
        raise _reject(f"Polygon is invalid: {explain_validity(geometry)}")

    # Geodesic area is signed per ring, so a hole wound the same way as its
    # shell would be added instead of subtracted. Orienting first makes the
    # area, the stored geometry, and the response independent of input winding.
    oriented = orient(geometry, sign=1.0)
    if not isinstance(oriented, Polygon):
        raise _reject("Polygon must not be empty.")

    area_m2, _perimeter = _GEOD.geometry_area_perimeter(oriented)
    area_km2 = abs(area_m2) / 1_000_000
    if not math.isfinite(area_km2) or area_km2 <= 0:
        raise _reject("Polygon area must be greater than zero.")
    if area_km2 > max_area_km2:
        raise _reject(f"Polygon area is {area_km2:.1f} km2; the limit is {max_area_km2:g} km2.")

    return ValidatedPolygon(polygon=oriented, area_km2=area_km2)
