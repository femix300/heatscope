from typing import Any, cast

from httpx import AsyncClient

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
    assert deleted.status_code == 204
    missing = await api_client.get(f"/api/v1/areas/{created['id']}", headers=headers)
    assert missing.status_code == 404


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
    response = await api_client.get("/api/v1/areas")
    assert response.status_code == 401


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
