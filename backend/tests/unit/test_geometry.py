from typing import Any

import pytest
from shapely.geometry import mapping

from app.core.errors import InvalidGeometryError
from app.geospatial.geometry import validate_polygon
from tests.factories import make_bowtie_polygon, make_circle_polygon, make_polygon

SHELL = [[3.38, 6.44], [3.40, 6.44], [3.40, 6.46], [3.38, 6.46], [3.38, 6.44]]
HOLE = [[3.385, 6.445], [3.395, 6.445], [3.395, 6.455], [3.385, 6.455], [3.385, 6.445]]


def test_valid_polygon_reports_geodesic_area() -> None:
    validated = validate_polygon(make_polygon(), max_vertices=1000, max_area_km2=2500)
    assert 1.0 < validated.area_km2 < 1.5
    assert mapping(validated.polygon)["type"] == "Polygon"


def test_geometry_round_trips_coordinates() -> None:
    polygon = make_polygon()
    validated = validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)
    returned = mapping(validated.polygon)["coordinates"]
    assert [list(position) for position in returned[0]] == polygon["coordinates"][0]


def test_clockwise_input_is_normalised_to_counter_clockwise() -> None:
    polygon = make_polygon()
    polygon["coordinates"][0] = list(reversed(polygon["coordinates"][0]))
    validated = validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)
    assert validated.polygon.exterior.is_ccw
    assert {tuple(position) for position in mapping(validated.polygon)["coordinates"][0]} == {
        tuple(position) for position in polygon["coordinates"][0]
    }


def test_same_orientation_donut_subtracts_hole_area() -> None:
    # Shell and hole are both wound counter-clockwise here.
    donut = {"type": "Polygon", "coordinates": [SHELL, HOLE]}
    validated = validate_polygon(donut, max_vertices=1000, max_area_km2=2500)
    shell_only = validate_polygon(
        {"type": "Polygon", "coordinates": [SHELL]}, max_vertices=1000, max_area_km2=2500
    )
    hole_only = validate_polygon(
        {"type": "Polygon", "coordinates": [HOLE]}, max_vertices=1000, max_area_km2=2500
    )
    assert validated.area_km2 == pytest.approx(shell_only.area_km2 - hole_only.area_km2, rel=1e-9)
    assert validated.area_km2 == pytest.approx(3.67, abs=0.01)
    assert validated.polygon.exterior.is_ccw
    assert not validated.polygon.interiors[0].is_ccw


def test_donut_area_does_not_depend_on_hole_winding() -> None:
    same = validate_polygon(
        {"type": "Polygon", "coordinates": [SHELL, HOLE]},
        max_vertices=1000,
        max_area_km2=2500,
    )
    opposite = validate_polygon(
        {"type": "Polygon", "coordinates": [SHELL, list(reversed(HOLE))]},
        max_vertices=1000,
        max_area_km2=2500,
    )
    assert opposite.area_km2 == pytest.approx(same.area_km2, rel=1e-9)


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


@pytest.mark.parametrize(
    "extra",
    [
        {"crs": {"type": "name", "properties": {"name": "EPSG:3857"}}},
        {"bbox": [3.38, 6.44, 3.40, 6.46]},
    ],
)
def test_extra_geometry_members_are_rejected(extra: dict[str, Any]) -> None:
    polygon = {**make_polygon(), **extra}
    with pytest.raises(InvalidGeometryError):
        validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)


def test_zero_area_collinear_polygon_is_rejected() -> None:
    polygon = {
        "type": "Polygon",
        "coordinates": [[[3.38, 6.44], [3.39, 6.44], [3.40, 6.44], [3.38, 6.44]]],
    }
    with pytest.raises(InvalidGeometryError):
        validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)


def test_degenerate_polygon_with_no_measurable_area_is_rejected() -> None:
    step = 1e-100
    polygon = {
        "type": "Polygon",
        "coordinates": [
            [
                [3.39, 6.45],
                [3.39 + step, 6.45],
                [3.39 + step, 6.45 + step],
                [3.39, 6.45 + step],
                [3.39, 6.45],
            ]
        ],
    }
    with pytest.raises(InvalidGeometryError):
        validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)


def test_antimeridian_crossing_polygon_is_rejected() -> None:
    polygon = {
        "type": "Polygon",
        "coordinates": [[[179.0, 6.0], [-179.0, 6.0], [-179.0, 7.0], [179.0, 7.0], [179.0, 6.0]]],
    }
    with pytest.raises(InvalidGeometryError):
        validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)


def test_polygon_beside_antimeridian_is_accepted() -> None:
    polygon = {
        "type": "Polygon",
        "coordinates": [[[179.9, 6.0], [180.0, 6.0], [180.0, 6.1], [179.9, 6.1], [179.9, 6.0]]],
    }
    validated = validate_polygon(polygon, max_vertices=1000, max_area_km2=2500)
    assert validated.area_km2 > 0


def test_vertex_limit_boundary() -> None:
    validate_polygon(make_circle_polygon(1000), max_vertices=1000, max_area_km2=2500)
    with pytest.raises(InvalidGeometryError):
        validate_polygon(make_circle_polygon(1001), max_vertices=1000, max_area_km2=2500)


def test_vertex_limit_is_total_across_rings() -> None:
    shell = make_circle_polygon(600, radius_degrees=0.01)["coordinates"][0]
    hole = make_circle_polygon(400)["coordinates"][0]
    validate_polygon(
        {"type": "Polygon", "coordinates": [shell, hole]},
        max_vertices=1000,
        max_area_km2=2500,
    )
    hole = make_circle_polygon(401)["coordinates"][0]
    with pytest.raises(InvalidGeometryError):
        validate_polygon(
            {"type": "Polygon", "coordinates": [shell, hole]},
            max_vertices=1000,
            max_area_km2=2500,
        )


def test_oversized_ring_is_rejected_without_scanning_positions() -> None:
    # The trailing garbage would fail position validation if the scan reached
    # it; the vertex error proves the cap bails out first.
    ring = make_circle_polygon(2000)["coordinates"][0]
    ring[-2] = ["not", "a position"]
    with pytest.raises(InvalidGeometryError) as raised:
        validate_polygon(
            {"type": "Polygon", "coordinates": [ring]},
            max_vertices=1000,
            max_area_km2=2500,
        )
    assert raised.value.details is not None
    assert "vertices" in raised.value.details[0].issue


def test_huge_ring_is_rejected() -> None:
    with pytest.raises(InvalidGeometryError):
        validate_polygon(make_circle_polygon(100_000), max_vertices=1000, max_area_km2=2500)


def test_area_limit_brackets_2500_km2() -> None:
    # A 0.45-degree square at Lagos is roughly 50 km a side, just under the
    # limit; a 0.46-degree square is just over it.
    under = validate_polygon(
        make_polygon(half_side_degrees=0.225), max_vertices=1000, max_area_km2=2500
    )
    assert 2400 < under.area_km2 < 2500
    with pytest.raises(InvalidGeometryError):
        validate_polygon(make_polygon(half_side_degrees=0.23), max_vertices=1000, max_area_km2=2500)
