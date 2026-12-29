import math
from dataclasses import dataclass
from typing import Any

from pyproj import Transformer
from shapely import get_coordinates, set_coordinates
from shapely.geometry import Polygon, box, mapping
from shapely.ops import orient

from app.core.errors import InvalidGeometryError, LimitExceededError

# Clipped fragments below this area are slivers from an edge grazing a cell
# corner: they carry a weather sample and a band for effectively no ground,
# and their area would round to 0.000000 km2 at 6 decimal places.
MIN_CELL_AREA_M2 = 1.0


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
    if not math.isfinite(longitude) or not math.isfinite(latitude):
        raise InvalidGeometryError("Coordinates must be finite to choose a UTM zone.")
    if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
        raise InvalidGeometryError("Coordinates outside longitude/latitude range.")
    # Northern EPSG for both hemispheres: the southern false northing is not
    # divisible by every resolution, which would shift grid alignment for
    # polygons straddling the equator. Transverse Mercator handles negative
    # northings fine at city scale.
    zone = min(60, int((longitude + 180) // 6) + 1)
    return 32600 + zone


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
    the returned GeoJSON and centres are longitude/latitude. Clipped cells
    under MIN_CELL_AREA_M2 (1 m2) are dropped as slivers.
    """
    projected, epsg = _project(polygon)
    to_wgs84 = Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
    start_x, start_y, rows, columns = _bounding_grid(
        projected, resolution_meters, min_resolution_meters, max_resolution_meters, max_cells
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
            if clipped.is_empty or clipped.area < MIN_CELL_AREA_M2:
                continue
            if clipped.geom_type not in {"Polygon", "MultiPolygon"}:
                continue
            # The centre is the weather sample point, so it must lie inside
            # the clipped cell; a concave clip's centroid can fall outside.
            centre_projected = (
                square.centroid
                if clipped.contains(square.centroid)
                else clipped.representative_point()
            )
            centre_lon, centre_lat = to_wgs84.transform(centre_projected.x, centre_projected.y)
            geometry_wgs84 = orient(_transform(clipped, to_wgs84), sign=1.0)
            cells.append(
                GridCell(
                    index=len(cells),
                    # Absolute UTM indices, stable if the polygon is edited;
                    # row increases northward.
                    row=round(cell_min_y / resolution_meters),
                    column=round(cell_min_x / resolution_meters),
                    center_longitude=round(centre_lon, 7),
                    center_latitude=round(centre_lat, 7),
                    geometry=_round_geometry(mapping(geometry_wgs84)),
                    area_km2=round(clipped.area / 1_000_000, 6),
                )
            )
    if not cells:
        raise InvalidGeometryError("Polygon produced no grid cells.")
    return tuple(cells)


def _project(polygon: Polygon) -> tuple[Polygon, int]:
    if polygon.is_empty or not polygon.is_valid:
        raise InvalidGeometryError("Polygon must be valid and non-empty to grid.")
    centroid = polygon.centroid
    epsg = utm_epsg_for(centroid.x, centroid.y)
    to_projected = Transformer.from_crs("EPSG:4326", f"EPSG:{epsg}", always_xy=True)
    projected = _transform(polygon, to_projected)
    if not isinstance(projected, Polygon) or projected.is_empty:
        raise InvalidGeometryError("Polygon could not be projected for grid generation.")
    return projected, epsg


def _bounding_grid(
    projected: Polygon,
    resolution_meters: int,
    min_resolution_meters: int,
    max_resolution_meters: int,
    max_cells: int,
) -> tuple[int, int, int, int]:
    if isinstance(resolution_meters, bool) or not isinstance(resolution_meters, int):
        raise LimitExceededError("Resolution must be a whole number of metres.")
    if not min_resolution_meters <= resolution_meters <= max_resolution_meters:
        raise LimitExceededError(
            f"Resolution {resolution_meters} m is outside the supported "
            f"{min_resolution_meters}-{max_resolution_meters} m range."
        )
    min_x, min_y, max_x, max_y = projected.bounds
    # Area alone permits a continent-wide strip where UTM distortion makes
    # cells far from the central meridian nothing like the stated size.
    if max_x - min_x > 100_000 or max_y - min_y > 100_000:
        raise LimitExceededError("Polygon extent exceeds 100 km; split it into smaller areas.")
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
    return start_x, start_y, rows, columns


def estimate_grid_cells(
    polygon: Polygon,
    resolution_meters: int,
    *,
    min_resolution_meters: int = 100,
    max_resolution_meters: int = 1000,
    max_cells: int = 10_000,
) -> int:
    """Bounding-grid cell count without generating cells.

    Submission runs this so an oversized analysis is rejected at the API
    instead of after grid generation in the worker. The clipped count can
    only be lower, so the estimate never understates the work.
    """
    projected, _epsg = _project(polygon)
    _start_x, _start_y, rows, columns = _bounding_grid(
        projected, resolution_meters, min_resolution_meters, max_resolution_meters, max_cells
    )
    return rows * columns
