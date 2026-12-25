import pytest

from app.core.errors import InvalidGeometryError
from app.geospatial.geometry import validate_polygon
from tests.factories import make_bowtie_polygon, make_circle_polygon, make_polygon


def test_valid_polygon_reports_geodesic_area() -> None:
    validated = validate_polygon(make_polygon(), max_vertices=1000, max_area_km2=2500)
    assert 1.0 < validated.area_km2 < 1.5
    assert validated.vertex_count == 4
    assert validated.geojson["type"] == "Polygon"


def test_self_intersecting_polygon_is_rejected() -> None:
    with pytest.raises(InvalidGeometryError):
        validate_polygon(make_bowtie_polygon(), max_vertices=1000, max_area_km2=2500)


def test_unclosed_ring_is_rejected() -> None:
    polygon = make_polygon()
    polygon["coordinates"][0] = polygon["coordinates"][0][:-1]
    with pytest.raises(InvalidGeometryError):
        validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)


def test_wrong_geometry_type_is_rejected() -> None:
    with pytest.raises(InvalidGeometryError):
        validate_polygon(
            {"type": "Point", "coordinates": [3.39, 6.45]},
            max_vertices=1000,
            max_area_km2=2500,
        )


def test_out_of_range_coordinates_are_rejected() -> None:
    polygon = make_polygon(centre_longitude=190.0)
    with pytest.raises(InvalidGeometryError):
        validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)


def test_vertex_limit_boundary() -> None:
    validate_polygon(make_circle_polygon(1000), max_vertices=1000, max_area_km2=2500)
    with pytest.raises(InvalidGeometryError):
        validate_polygon(make_circle_polygon(1001), max_vertices=1000, max_area_km2=2500)


def test_area_limit_boundary() -> None:
    polygon = make_polygon(half_side_degrees=0.5)
    validated = validate_polygon(polygon, max_vertices=1000, max_area_km2=100_000)
    validate_polygon(polygon, max_vertices=1000, max_area_km2=validated.area_km2)
    with pytest.raises(InvalidGeometryError):
        validate_polygon(polygon, max_vertices=1000, max_area_km2=validated.area_km2 - 1)
