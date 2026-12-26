from typing import Any, cast

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from tests.factories import make_bowtie_polygon, make_circle_polygon, make_polygon
from tests.integration.auth.test_auth_api import login, register


async def auth_headers(client: AsyncClient, email: str) -> dict[str, str]:
    await register(client, email)
    data = await login(client, email)
    return {"Authorization": f"Bearer {data['accessToken']}"}


async def create_area(
    client: AsyncClient, headers: dict[str, str], name: str = "Ikeja study area"
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/areas",
        json={"name": name, "geometry": make_polygon()},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return cast("dict[str, Any]", response.json()["data"])


async def test_area_crud_round_trip(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    created = await create_area(api_client, headers)
    assert created["geometry"]["type"] == "Polygon"
    assert created["areaKm2"] > 0
    assert created["createdAt"].endswith("Z")

    fetched = await api_client.get(f"/api/v1/areas/{created['id']}", headers=headers)
    assert fetched.status_code == 200
    fetched_data = fetched.json()["data"]
    assert fetched_data["id"] == created["id"]
    assert fetched_data["name"] == "Ikeja study area"
    assert fetched_data["geometry"]["coordinates"] == make_polygon()["coordinates"]
    assert fetched_data["areaKm2"] == pytest.approx(created["areaKm2"])

    listed = await api_client.get("/api/v1/areas", headers=headers)
    assert listed.status_code == 200
    body = listed.json()
    assert [area["id"] for area in body["data"]] == [created["id"]]
    assert body["meta"]["pagination"] == {
        "page": 1,
        "limit": 20,
        "total": 1,
        "totalPages": 1,
    }

    updated = await api_client.patch(
        f"/api/v1/areas/{created['id']}",
        json={"name": "Ikeja renamed"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["name"] == "Ikeja renamed"

    deleted = await api_client.delete(f"/api/v1/areas/{created['id']}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["data"]["message"] == "Area deleted successfully."
    missing = await api_client.get(f"/api/v1/areas/{created['id']}", headers=headers)
    assert missing.status_code == 404
    deleted_again = await api_client.delete(f"/api/v1/areas/{created['id']}", headers=headers)
    assert deleted_again.status_code == 404
    assert deleted_again.json()["error"]["code"] == "NOT_FOUND"


async def test_cross_user_access_returns_404(api_client: AsyncClient) -> None:
    owner_headers = await auth_headers(api_client, "owner@example.com")
    created = await create_area(api_client, owner_headers)
    other_headers = await auth_headers(api_client, "other@example.com")

    for method, kwargs in [
        ("get", {}),
        ("patch", {"json": {"name": "Hijacked"}}),
        ("delete", {}),
    ]:
        response = await getattr(api_client, method)(
            f"/api/v1/areas/{created['id']}", headers=other_headers, **kwargs
        )
        assert response.status_code == 404, (method, response.text)
        assert response.json()["error"]["code"] == "NOT_FOUND"

    listed = await api_client.get("/api/v1/areas", headers=other_headers)
    assert listed.json()["data"] == []


async def test_areas_require_authentication(api_client: AsyncClient) -> None:
    area_id = "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"
    attempts: list[tuple[str, str, dict[str, Any]]] = [
        ("get", "/api/v1/areas", {}),
        ("get", f"/api/v1/areas/{area_id}", {}),
        ("post", "/api/v1/areas", {"json": {"name": "Nope", "geometry": make_polygon()}}),
        ("patch", f"/api/v1/areas/{area_id}", {"json": {"name": "Nope"}}),
        ("delete", f"/api/v1/areas/{area_id}", {}),
    ]
    for method, path, kwargs in attempts:
        response = await getattr(api_client, method)(path, **kwargs)
        assert response.status_code == 401, (method, path, response.text)
        assert response.json()["error"]["code"] == "UNAUTHORIZED"
        assert response.headers["www-authenticate"] == "Bearer"


async def test_invalid_geometry_returns_invalid_geometry_code(
    api_client: AsyncClient,
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    bowtie = await api_client.post(
        "/api/v1/areas",
        json={"name": "Bad", "geometry": make_bowtie_polygon()},
        headers=headers,
    )
    assert bowtie.status_code == 400
    assert bowtie.json()["error"]["code"] == "INVALID_GEOMETRY"

    too_many_vertices = await api_client.post(
        "/api/v1/areas",
        json={"name": "Dense", "geometry": make_circle_polygon(1001)},
        headers=headers,
    )
    assert too_many_vertices.status_code == 400
    assert too_many_vertices.json()["error"]["code"] == "INVALID_GEOMETRY"

    too_large = await api_client.post(
        "/api/v1/areas",
        json={"name": "Huge", "geometry": make_polygon(half_side_degrees=0.5)},
        headers=headers,
    )
    assert too_large.status_code == 400
    assert too_large.json()["error"]["code"] == "INVALID_GEOMETRY"


def _signed_ring_area(ring: list[list[float]]) -> float:
    return sum(
        ring[index][0] * ring[index + 1][1] - ring[index + 1][0] * ring[index][1]
        for index in range(len(ring) - 1)
    )


async def test_donut_round_trip_normalises_orientation_and_stores_srid(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    shell = [[3.38, 6.44], [3.40, 6.44], [3.40, 6.46], [3.38, 6.46], [3.38, 6.44]]
    # Hole wound the same way as the shell; its area must still subtract.
    hole = [[3.385, 6.445], [3.395, 6.445], [3.395, 6.455], [3.385, 6.455], [3.385, 6.445]]
    response = await api_client.post(
        "/api/v1/areas",
        json={
            "name": "Donut",
            "geometry": {"type": "Polygon", "coordinates": [shell, hole]},
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    created = response.json()["data"]
    assert created["areaKm2"] == pytest.approx(3.67, abs=0.01)
    rings = created["geometry"]["coordinates"]
    assert _signed_ring_area(rings[0]) > 0
    assert _signed_ring_area(rings[1]) < 0
    assert {tuple(position) for position in rings[0]} == {tuple(p) for p in shell}
    assert {tuple(position) for position in rings[1]} == {tuple(p) for p in hole}

    engine = create_async_engine(integration_settings.database_url)
    try:
        async with engine.connect() as connection:
            srid = await connection.scalar(
                text("SELECT ST_SRID(geometry) FROM areas WHERE id = CAST(:id AS uuid)"),
                {"id": created["id"]},
            )
    finally:
        await engine.dispose()
    assert srid == 4326


async def test_geometry_edge_cases_return_invalid_geometry_code(
    api_client: AsyncClient,
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    cases = [
        {**make_polygon(), "crs": {"type": "name", "properties": {"name": "EPSG:3857"}}},
        {
            "type": "Polygon",
            "coordinates": [
                [[179.0, 6.0], [-179.0, 6.0], [-179.0, 7.0], [179.0, 7.0], [179.0, 6.0]]
            ],
        },
        {
            "type": "Polygon",
            "coordinates": [[[3.38, 6.44], [3.39, 6.44], [3.40, 6.44], [3.38, 6.44]]],
        },
    ]
    for geometry in cases:
        response = await api_client.post(
            "/api/v1/areas",
            json={"name": "Bad", "geometry": geometry},
            headers=headers,
        )
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "INVALID_GEOMETRY"


async def test_patch_explicit_null_returns_validation_error(
    api_client: AsyncClient,
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    created = await create_area(api_client, headers)
    for payload in ({"name": None}, {"name": "Renamed", "geometry": None}):
        response = await api_client.patch(
            f"/api/v1/areas/{created['id']}", json=payload, headers=headers
        )
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_patch_name_and_geometry_round_trip(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    created = await create_area(api_client, headers)

    renamed = await api_client.patch(
        f"/api/v1/areas/{created['id']}",
        json={"name": "Renamed only"},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    renamed_data = renamed.json()["data"]
    assert renamed_data["name"] == "Renamed only"
    assert renamed_data["geometry"]["coordinates"] == created["geometry"]["coordinates"]
    assert renamed_data["areaKm2"] == pytest.approx(created["areaKm2"])

    new_geometry = make_polygon(centre_longitude=3.42, half_side_degrees=0.01)
    moved = await api_client.patch(
        f"/api/v1/areas/{created['id']}",
        json={"geometry": new_geometry},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    moved_data = moved.json()["data"]
    assert moved_data["name"] == "Renamed only"
    assert moved_data["geometry"]["coordinates"] == new_geometry["coordinates"]
    assert moved_data["areaKm2"] > created["areaKm2"]

    fetched = await api_client.get(f"/api/v1/areas/{created['id']}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["data"]["geometry"]["coordinates"] == new_geometry["coordinates"]
    assert fetched.json()["data"]["name"] == "Renamed only"


async def test_area_list_pagination_and_sorting(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    bravo = await create_area(api_client, headers, name="Bravo")
    alpha_first = await create_area(api_client, headers, name="Alpha")
    alpha_second = await create_area(api_client, headers, name="Alpha")
    # Another user's area must not enter the owner's pages or totals.
    other_headers = await auth_headers(api_client, "other@example.com")
    await create_area(api_client, other_headers, name="Alpha")

    alphas = sorted([alpha_first["id"], alpha_second["id"]])

    async def listed_ids(params: dict[str, str | int]) -> tuple[list[str], dict[str, Any]]:
        response = await api_client.get("/api/v1/areas", params=params, headers=headers)
        assert response.status_code == 200, response.text
        body = response.json()
        return [area["id"] for area in body["data"]], body["meta"]["pagination"]

    # Name order, with the id tiebreak deciding between the two Alphas.
    ids, pagination = await listed_ids({"sort": "name"})
    assert ids == [*alphas, bravo["id"]]
    assert pagination == {"page": 1, "limit": 20, "total": 3, "totalPages": 1}

    ids, _ = await listed_ids({"sort": "-name"})
    assert ids == [bravo["id"], *reversed(alphas)]

    # Equal created_at values make the id tiebreak the whole ordering.
    engine = create_async_engine(integration_settings.database_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("UPDATE areas SET created_at = '2026-12-25T12:00:00Z'::timestamptz")
            )
    finally:
        await engine.dispose()
    all_ids = sorted([bravo["id"], *alphas])
    ids, _ = await listed_ids({"sort": "createdAt"})
    assert ids == all_ids
    ids, _ = await listed_ids({"sort": "-createdAt"})
    assert ids == list(reversed(all_ids))
    # The default sort is -createdAt.
    ids, _ = await listed_ids({})
    assert ids == list(reversed(all_ids))

    first_page, pagination = await listed_ids({"sort": "name", "limit": 2, "page": 1})
    second_page, pagination = await listed_ids({"sort": "name", "limit": 2, "page": 2})
    assert first_page == [*alphas]
    assert second_page == [bravo["id"]]
    assert pagination == {"page": 2, "limit": 2, "total": 3, "totalPages": 2}

    beyond, pagination = await listed_ids({"limit": 2, "page": 3})
    assert beyond == []
    assert pagination == {"page": 3, "limit": 2, "total": 3, "totalPages": 2}

    for limit in (1, 100):
        _, pagination = await listed_ids({"limit": limit})
        assert pagination["limit"] == limit

    invalid_params: list[tuple[dict[str, str | int], str]] = [
        ({"page": 0}, "page"),
        ({"page": 1_000_001}, "page"),
        ({"limit": 0}, "limit"),
        ({"limit": 101}, "limit"),
        ({"sort": "areaKm2"}, "sort"),
    ]
    for params, field in invalid_params:
        response = await api_client.get("/api/v1/areas", params=params, headers=headers)
        assert response.status_code == 400, (params, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        fields = {detail["field"] for detail in response.json()["error"]["details"]}
        assert field in fields
