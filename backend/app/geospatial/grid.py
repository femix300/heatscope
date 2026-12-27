import math
from dataclasses import dataclass
from typing import Any

from pyproj import Transformer
from shapely import get_coordinates, set_coordinates
from shapely.geometry import Polygon, box, mapping

from app.core.errors import InvalidGeometryError, LimitExceededError


@dataclass(frozen=True)
class GridCell:
    index: int
    row: int
    column: int
    center_longitude: float
    center_latitude: float
    geometry: dict[str, Any]
    area_km2: float


def _transform(geometry: Any, transformer: Transformer) -> Any:
    coordinates = get_coordinates(geometry)
    x_values, y_values = transformer.transform(coordinates[:, 0], coordinates[:, 1])
    return set_coordinates(geometry, list(zip(x_values, y_values, strict=True)))


def utm_epsg_for(longitude: float, latitude: float) -> int:
    zone = int((longitude + 180) // 6) + 1
    return (32600 if latitude >= 0 else 32700) + zone


def _round_geometry(geometry: dict[str, Any]) -> dict[str, Any]:
    def round_value(value: Any) -> Any:
        if isinstance(value, float):
            return round(value, 7)
        if isinstance(value, list | tuple):
            return [round_value(item) for item in value]
        return value

    return {
        "type": geometry["type"],
        "coordinates": round_value(geometry["coordinates"]),
    }


def generate_grid(
    polygon: Polygon,
    resolution_meters: int,
    *,
    min_resolution_meters: int = 100,
    max_resolution_meters: int = 1000,
    max_cells: int = 10_000,
) -> tuple[GridCell, ...]:
    """Square cells in the local UTM CRS, clipped to the polygon, WGS84 out.

    Metres do not exist in degrees, so generation happens projected; only
    the returned GeoJSON and centres are longitude/latitude.
    """
    if not min_resolution_meters <= resolution_meters <= max_resolution_meters:
        raise LimitExceededError(
            f"Resolution {resolution_meters} m is outside the supported "
            f"{min_resolution_meters}-{max_resolution_meters} m range."
        )
    if polygon.is_empty or not polygon.is_valid:
        raise InvalidGeometryError("Polygon must be valid and non-empty to grid.")

    centroid = polygon.centroid
    epsg = utm_epsg_for(centroid.x, centroid.y)
    to_projected = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    to_wgs84 = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
    projected = _transform(polygon, to_projected)
    if not isinstance(projected, Polygon) or projected.is_empty:
        raise InvalidGeometryError("Polygon could not be projected for grid generation.")

    min_x, min_y, max_x, max_y = projected.bounds
    # Align to resolution multiples so the same polygon grids identically
    # regardless of floating-point noise in the projection.
    start_x = math.floor(min_x / resolution_meters) * resolution_meters
    start_y = math.floor(min_y / resolution_meters) * resolution_meters
    columns = math.ceil((max_x - start_x) / resolution_meters)
    rows = math.ceil((max_y - start_y) / resolution_meters)
    # Enforce the cap on the bounding grid before generating anything; the
    # clipped count can only be lower.
    if rows * columns > max_cells:
        raise LimitExceededError(
            f"Grid would need up to {rows * columns} cells at "
            f"{resolution_meters} m; the limit is {max_cells}."
        )

    cells: list[GridCell] = []
    for row in range(rows):
        for column in range(columns):
            cell_min_x = start_x + column * resolution_meters
            cell_min_y = start_y + row * resolution_meters
            square = box(
                cell_min_x,
                cell_min_y,
                cell_min_x + resolution_meters,
                cell_min_y + resolution_meters,
            )
            clipped = square.intersection(projected)
            if clipped.is_empty or clipped.area <= 0:
                continue
            if clipped.geom_type not in {"Polygon", "MultiPolygon"}:
                continue
            centre_projected = (
                square.centroid if projected.contains(square.centroid) else clipped.centroid
            )
            centre_lon, centre_lat = to_wgs84.transform(centre_projected.x, centre_projected.y)
            geometry_wgs84 = _transform(clipped, to_wgs84)
            cells.append(
                GridCell(
                    index=len(cells),
                    row=row,
                    column=column,
                    center_longitude=round(centre_lon, 7),
                    center_latitude=round(centre_lat, 7),
                    geometry=_round_geometry(mapping(geometry_wgs84)),
                    area_km2=round(clipped.area / 1_000_000, 6),
                )
            )
    if not cells:
        raise InvalidGeometryError("Polygon produced no grid cells.")
    return tuple(cells)
