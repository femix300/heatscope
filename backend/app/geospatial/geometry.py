from dataclasses import dataclass
from typing import Any

from pyproj import Geod
from shapely.geometry import Polygon, mapping, shape
from shapely.validation import explain_validity

from app.core.errors import ErrorDetail, InvalidGeometryError

_GEOD = Geod(ellps="WGS84")


@dataclass(frozen=True)
class ValidatedPolygon:
    polygon: Polygon
    geojson: dict[str, Any]
    area_km2: float
    vertex_count: int


def _reject(issue: str) -> InvalidGeometryError:
    return InvalidGeometryError(
        "The supplied geometry is not usable.",
        details=[ErrorDetail(field="geometry", issue=issue)],
    )


def validate_polygon(
    geojson: dict[str, Any], max_vertices: int, max_area_km2: float
) -> ValidatedPolygon:
    if geojson.get("type") != "Polygon":
        raise _reject("Geometry type must be Polygon.")
    coordinates = geojson.get("coordinates")
    if not isinstance(coordinates, list) or not coordinates:
        raise _reject("Polygon coordinates must be a non-empty list of rings.")

    vertex_count = 0
    for ring in coordinates:
        if not isinstance(ring, list) or len(ring) < 4:
            raise _reject("Each ring must contain at least four positions.")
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
        if ring[0] != ring[-1]:
            raise _reject("Each ring must be closed: first and last positions must match.")
        vertex_count += len(ring) - 1

    if vertex_count > max_vertices:
        raise _reject(f"Polygon has {vertex_count} vertices; the limit is {max_vertices}.")

    try:
        geometry = shape(geojson)
    except Exception as error:
        raise _reject("Polygon coordinates could not be parsed.") from error
    if not isinstance(geometry, Polygon) or geometry.is_empty:
        raise _reject("Polygon must not be empty.")
    if not geometry.is_valid:
        raise _reject(f"Polygon is invalid: {explain_validity(geometry)}")

    area_m2, _perimeter = _GEOD.geometry_area_perimeter(geometry)
    area_km2 = abs(area_m2) / 1_000_000
    if area_km2 > max_area_km2:
        raise _reject(f"Polygon area is {area_km2:.1f} km2; the limit is {max_area_km2:g} km2.")

    return ValidatedPolygon(
        polygon=geometry,
        geojson=dict(mapping(geometry)),
        area_km2=area_km2,
        vertex_count=vertex_count,
    )
