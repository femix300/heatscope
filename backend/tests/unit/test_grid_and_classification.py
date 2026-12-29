import pytest
from shapely.geometry import Polygon

from app.core.errors import LimitExceededError, ValidationAppError
from app.geospatial.classification import HeatBand, HeatThresholds, classify_temperature
from app.geospatial.geometry import validate_polygon
from app.geospatial.grid import generate_grid, utm_epsg_for

LAGOS_GEOJSON = {
    "type": "Polygon",
    "coordinates": [
        [[3.385, 6.445], [3.395, 6.445], [3.395, 6.455], [3.385, 6.455], [3.385, 6.445]]
    ],
}
THRESHOLDS = HeatThresholds(moderate_celsius=30.0, high_celsius=33.0, very_high_celsius=36.0)


def lagos_polygon() -> Polygon:
    return validate_polygon(LAGOS_GEOJSON, max_vertices=1000, max_area_km2=2500).polygon


def test_lagos_grid_at_500m_has_stable_cell_count() -> None:
    first = generate_grid(lagos_polygon(), 500)
    second = generate_grid(lagos_polygon(), 500)
    assert len(first) == 12
    assert first == second
    assert [cell.index for cell in first] == list(range(12))
    for cell in first:
        assert 3.385 <= cell.center_longitude <= 3.395
        assert 6.445 <= cell.center_latitude <= 6.455
        assert cell.geometry["type"] in {"Polygon", "MultiPolygon"}
        assert 0 < cell.area_km2 <= 0.25


def test_grid_resolution_bounds_are_enforced() -> None:
    with pytest.raises(LimitExceededError):
        generate_grid(lagos_polygon(), 99)
    with pytest.raises(LimitExceededError):
        generate_grid(lagos_polygon(), 1001)


def test_grid_cell_cap_is_enforced_before_generation() -> None:
    with pytest.raises(LimitExceededError):
        generate_grid(lagos_polygon(), 100, max_cells=100)
    # The same polygon fits under the real cap.
    assert len(generate_grid(lagos_polygon(), 100)) == 144


def test_grid_clips_cells_to_polygon_with_hole() -> None:
    donut = validate_polygon(
        {
            "type": "Polygon",
            "coordinates": [
                [[3.38, 6.44], [3.40, 6.44], [3.40, 6.46], [3.38, 6.46], [3.38, 6.44]],
                [[3.388, 6.448], [3.392, 6.448], [3.392, 6.452], [3.388, 6.452], [3.388, 6.448]],
            ],
        },
        max_vertices=1000,
        max_area_km2=2500,
    ).polygon
    cells = generate_grid(donut, 500)
    total_area = sum(cell.area_km2 for cell in cells)
    assert total_area < 2.2 * 2.2
    assert all(cell.area_km2 <= 0.25 for cell in cells)


def test_utm_zone_selection() -> None:
    assert utm_epsg_for(3.39, 6.45) == 32631
    # Northern EPSG both hemispheres, so equator-straddling grids align.
    assert utm_epsg_for(3.39, -6.45) == 32631
    assert utm_epsg_for(180.0, 0.0) == 32660
    assert utm_epsg_for(-180.0, 0.0) == 32601
    assert utm_epsg_for(-0.12, 51.5) == 32630


@pytest.mark.parametrize(
    ("temperature", "band"),
    [
        (20.0, HeatBand.LOW),
        (29.9999, HeatBand.LOW),
        (30.0, HeatBand.MODERATE),
        (32.9999, HeatBand.MODERATE),
        (33.0, HeatBand.HIGH),
        (35.9999, HeatBand.HIGH),
        (36.0, HeatBand.VERY_HIGH),
        (45.0, HeatBand.VERY_HIGH),
    ],
)
def test_classification_boundaries(temperature: float, band: HeatBand) -> None:
    assert classify_temperature(temperature, THRESHOLDS) is band


def test_classification_uses_configured_thresholds_not_hardcoded() -> None:
    shifted = HeatThresholds(moderate_celsius=25.0, high_celsius=28.0, very_high_celsius=31.0)
    assert classify_temperature(30.0, shifted) is HeatBand.HIGH
    assert classify_temperature(30.0, THRESHOLDS) is HeatBand.MODERATE


def test_thresholds_must_be_strictly_increasing() -> None:
    with pytest.raises(ValidationAppError):
        HeatThresholds(moderate_celsius=33.0, high_celsius=33.0, very_high_celsius=36.0)
    with pytest.raises(ValidationAppError):
        classify_temperature(float("nan"), THRESHOLDS)


def test_grid_centres_stay_inside_cells_with_centred_hole() -> None:
    from shapely.geometry import Point, shape

    donut = validate_polygon(
        {
            "type": "Polygon",
            "coordinates": [
                [[3.38, 6.44], [3.40, 6.44], [3.40, 6.46], [3.38, 6.46], [3.38, 6.44]],
                [[3.388, 6.448], [3.392, 6.448], [3.392, 6.452], [3.388, 6.452], [3.388, 6.448]],
            ],
        },
        max_vertices=1000,
        max_area_km2=2500,
    ).polygon
    for cell in generate_grid(donut, 500):
        centre = Point(cell.center_longitude, cell.center_latitude)
        assert shape(cell.geometry).covers(centre)
        assert donut.covers(centre)


def test_grid_output_rings_are_counterclockwise() -> None:
    from shapely.geometry import shape
    from shapely.ops import orient

    for cell in generate_grid(lagos_polygon(), 500):
        geometry = shape(cell.geometry)
        assert geometry.equals(orient(geometry, sign=1.0))


def test_grid_rejects_continent_wide_strip() -> None:
    strip = validate_polygon(
        {
            "type": "Polygon",
            "coordinates": [
                [[-11.0, 6.44], [11.0, 6.44], [11.0, 6.449], [-11.0, 6.449], [-11.0, 6.44]]
            ],
        },
        max_vertices=1000,
        max_area_km2=2500,
    ).polygon
    with pytest.raises(LimitExceededError):
        generate_grid(strip, 1000)


def test_grid_drops_diagonal_sliver_cells() -> None:
    # A hair-thin triangular spike east of the square: its clipped pieces
    # are each under 1 m2, so they must not become cells of their own.
    spiked = validate_polygon(
        {
            "type": "Polygon",
            "coordinates": [
                [
                    [3.385, 6.445],
                    [3.395, 6.445],
                    [3.395, 6.45],
                    [3.400, 6.450000005],
                    [3.395, 6.45000001],
                    [3.395, 6.455],
                    [3.385, 6.455],
                    [3.385, 6.445],
                ]
            ],
        },
        max_vertices=1000,
        max_area_km2=2500,
    ).polygon
    cells = generate_grid(spiked, 500)
    assert len(cells) == len(generate_grid(lagos_polygon(), 500))
    for cell in cells:
        assert cell.area_km2 >= 0.000001
        assert cell.center_longitude <= 3.395
