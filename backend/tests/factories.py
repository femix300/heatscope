import math
from typing import Any


def make_polygon(
    centre_longitude: float = 3.39,
    centre_latitude: float = 6.45,
    half_side_degrees: float = 0.005,
) -> dict[str, Any]:
    """Small square near Ikeja, Lagos. Roughly 1.2 km2 at the default size."""
    west = centre_longitude - half_side_degrees
    east = centre_longitude + half_side_degrees
    south = centre_latitude - half_side_degrees
    north = centre_latitude + half_side_degrees
    return {
        "type": "Polygon",
        "coordinates": [
            [[west, south], [east, south], [east, north], [west, north], [west, south]]
        ],
    }


def make_circle_polygon(vertex_count: int, radius_degrees: float = 0.005) -> dict[str, Any]:
    ring = [
        [
            3.39 + radius_degrees * math.cos(2 * math.pi * index / vertex_count),
            6.45 + radius_degrees * math.sin(2 * math.pi * index / vertex_count),
        ]
        for index in range(vertex_count)
    ]
    ring.append(list(ring[0]))
    return {"type": "Polygon", "coordinates": [ring]}


def make_bowtie_polygon() -> dict[str, Any]:
    return {
        "type": "Polygon",
        "coordinates": [[[3.38, 6.44], [3.40, 6.46], [3.40, 6.44], [3.38, 6.46], [3.38, 6.44]]],
    }
