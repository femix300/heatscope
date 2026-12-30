import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.db.session import create_engine, create_session_factory
from app.modules.analyses.dependencies import build_analysis_service
from app.modules.analyses.service import ExecutionOutcome
from tests.integration.areas.test_areas_api import auth_headers, create_area


def submit_payload(area_id: str, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "Ikeja heat check",
        "areaId": area_id,
        "startDate": "2026-12-01",
        "endDate": "2026-12-07",
        "resolutionMeters": 500,
        "dataMode": "synthetic",
    }
    payload.update(overrides)
    return payload


async def execute_analysis(settings: Settings, analysis_id: str) -> ExecutionOutcome:
    engine = create_engine(settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            service = build_analysis_service(session, settings, lambda _id: None)
            try:
                result = await service.execute(uuid.UUID(analysis_id))
                return result.outcome
            finally:
                await service.aclose()
    finally:
        await engine.dispose()


async def test_submit_poll_execute_and_fetch_results(
    api_client: AsyncClient,
    integration_settings: Settings,
    enqueued_analyses: list[object],
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)

    submitted = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area["id"]), headers=headers
    )
    assert submitted.status_code == 202, submitted.text
    data = submitted.json()["data"]
    assert data["status"] == "queued"
    assert data["stage"] == "queued"
    assert data["dataMode"] == "synthetic"
    assert data["startedAt"] is None
    assert data["errorCode"] is None
    assert submitted.headers["location"] == f"/api/v1/analyses/{data['id']}"
    assert enqueued_analyses == [uuid.UUID(data["id"])]

    early = await api_client.get(f"/api/v1/analyses/{data['id']}/results", headers=headers)
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "INVALID_STATE"

    # The worker runs the same service the task wrapper calls; synthetic
    # mode keeps the suite off the network.
    outcome = await execute_analysis(integration_settings, data["id"])
    assert outcome is ExecutionOutcome.SUCCEEDED

    polled = await api_client.get(f"/api/v1/analyses/{data['id']}", headers=headers)
    assert polled.status_code == 200
    assert polled.json()["data"]["status"] == "succeeded"
    assert polled.json()["data"]["stage"] == "completed"
    assert polled.json()["data"]["completedAt"] is not None

    results = await api_client.get(f"/api/v1/analyses/{data['id']}/results", headers=headers)
    assert results.status_code == 200, results.text
    assert results.headers["cache-control"] == "private"
    etag = results.headers["etag"]
    conditional = await api_client.get(
        f"/api/v1/analyses/{data['id']}/results",
        headers={**headers, "If-None-Match": etag},
    )
    assert conditional.status_code == 304
    assert conditional.content == b""
    body = results.json()["data"]
    assert body["statistics"]["cellCount"] > 0
    assert body["statistics"]["heatThresholds"] == {
        "moderateCelsius": 30.0,
        "highCelsius": 33.0,
        "veryHighCelsius": 36.0,
    }
    assert body["provenance"]["containsSynthetic"] is True
    assert body["provenance"]["observationCount"] == 168
    assert body["provenance"]["dataMode"] == "synthetic"
    assert body["provenance"]["syntheticSeed"] == 42
    assert body["heatmap"]["type"] == "FeatureCollection"
    features = body["heatmap"]["features"]
    assert len(features) == body["statistics"]["cellCount"]
    for feature in features:
        assert feature["geometry"]["type"] in {"Polygon", "MultiPolygon"}
        assert feature["properties"]["containsSynthetic"] is True
        assert feature["properties"]["heatBand"] in {
            "low",
            "moderate",
            "high",
            "very_high",
        }

    # Duplicate delivery cannot re-run or duplicate cells.
    duplicate = await execute_analysis(integration_settings, data["id"])
    assert duplicate is ExecutionOutcome.NOT_CLAIMED
    engine = create_async_engine(integration_settings.database_url)
    async with engine.connect() as connection:
        count = await connection.scalar(
            text("SELECT count(*) FROM analysis_cells WHERE analysis_id = :id"),
            {"id": data["id"]},
        )
        geometry_type = await connection.scalar(
            text(
                "SELECT GeometryType(geometry) FROM analysis_cells WHERE analysis_id = :id LIMIT 1"
            ),
            {"id": data["id"]},
        )
    await engine.dispose()
    assert count == body["statistics"]["cellCount"]
    assert geometry_type == "MULTIPOLYGON"


async def test_cross_user_analysis_access_returns_404(api_client: AsyncClient) -> None:
    owner_headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, owner_headers)
    submitted = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area["id"]), headers=owner_headers
    )
    analysis_id = submitted.json()["data"]["id"]
    other_headers = await auth_headers(api_client, "other@example.com")

    for path in (f"/api/v1/analyses/{analysis_id}", f"/api/v1/analyses/{analysis_id}/results"):
        response = await api_client.get(path, headers=other_headers)
        assert response.status_code == 404, (path, response.text)
        assert response.json()["error"]["code"] == "NOT_FOUND"

    # Submitting against another user's area is also a 404.
    hijack = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area["id"]), headers=other_headers
    )
    assert hijack.status_code == 404


async def test_idempotent_submission_replays_and_conflicts(
    api_client: AsyncClient, enqueued_analyses: list[object]
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    key_headers = {**headers, "Idempotency-Key": "00000000-0000-4000-8000-000000000001"}

    first = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area["id"]), headers=key_headers
    )
    second = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area["id"]), headers=key_headers
    )
    assert first.status_code == second.status_code == 202
    assert first.json()["data"]["id"] == second.json()["data"]["id"]
    assert len(enqueued_analyses) == 1

    conflict = await api_client.post(
        "/api/v1/analyses",
        json=submit_payload(area["id"], resolutionMeters=250),
        headers=key_headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_too_recent_hybrid_dates_rejected_at_submission(
    api_client: AsyncClient,
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    today = datetime.now(UTC).date()
    response = await api_client.post(
        "/api/v1/analyses",
        json=submit_payload(
            area["id"],
            startDate=(today - timedelta(days=3)).isoformat(),
            endDate=today.isoformat(),
            dataMode="hybrid",
        ),
        headers=headers,
    )
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "INVALID_DATE_RANGE"
    assert (today - timedelta(days=6)).isoformat() in response.json()["error"]["message"]


async def test_submission_validation_and_auth(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)

    unauthenticated = await api_client.post("/api/v1/analyses", json=submit_payload(area["id"]))
    assert unauthenticated.status_code == 401

    bad_resolution = await api_client.post(
        "/api/v1/analyses",
        json=submit_payload(area["id"], resolutionMeters=50),
        headers=headers,
    )
    assert bad_resolution.status_code == 400
    assert bad_resolution.json()["error"]["code"] == "VALIDATION_ERROR"

    float_resolution = await api_client.post(
        "/api/v1/analyses",
        json=submit_payload(area["id"], resolutionMeters=500.0),
        headers=headers,
    )
    assert float_resolution.status_code == 400
    assert float_resolution.json()["error"]["code"] == "VALIDATION_ERROR"

    snake_case = await api_client.post(
        "/api/v1/analyses",
        json={"name": "x", "area_id": area["id"]},
        headers=headers,
    )
    assert snake_case.status_code == 400

    missing = await api_client.get(f"/api/v1/analyses/{uuid.uuid4()}", headers=headers)
    assert missing.status_code == 404


async def submit_analysis(
    api_client: AsyncClient, headers: dict[str, str], area_id: str, name: str
) -> str:
    response = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area_id, name=name), headers=headers
    )
    assert response.status_code == 202, response.text
    return str(response.json()["data"]["id"])


async def set_analysis_fields(
    settings: Settings,
    analysis_id: str,
    *,
    name: str,
    status: str,
    created_at: datetime,
) -> None:
    stage = {"queued": "queued", "succeeded": "completed", "failed": "failed"}[status]
    # Succeeded rows must carry provenance and statistics; the check
    # constraint ties the two together.
    terminal_payload = "{}" if status == "succeeded" else None
    engine = create_async_engine(settings.database_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE analyses SET name = :name, status = :status, "
                    "stage = :stage, created_at = CAST(:created_at AS timestamptz), "
                    "provenance = CAST(:provenance AS jsonb), "
                    "statistics = CAST(:statistics AS jsonb) "
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {
                    "id": analysis_id,
                    "name": name,
                    "status": status,
                    "stage": stage,
                    "created_at": created_at,
                    "provenance": terminal_payload,
                    "statistics": terminal_payload,
                },
            )
    finally:
        await engine.dispose()


async def test_analysis_list_empty_history_and_auth(api_client: AsyncClient) -> None:
    unauthenticated = await api_client.get("/api/v1/analyses")
    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "UNAUTHORIZED"

    headers = await auth_headers(api_client, "owner@example.com")
    empty = await api_client.get("/api/v1/analyses", headers=headers)
    assert empty.status_code == 200, empty.text
    assert empty.json()["data"] == []
    assert empty.json()["meta"]["pagination"] == {
        "page": 1,
        "limit": 20,
        "total": 0,
        "totalPages": 0,
    }

    area = await create_area(api_client, headers)
    analysis_id = await submit_analysis(api_client, headers, area["id"], "Ikeja heat check")

    listed = await api_client.get("/api/v1/analyses", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["data"]] == [analysis_id]
    assert listed.json()["data"][0]["dataMode"] == "synthetic"
    assert listed.json()["meta"]["pagination"]["total"] == 1

    other_headers = await auth_headers(api_client, "other@example.com")
    other_listed = await api_client.get("/api/v1/analyses", headers=other_headers)
    assert other_listed.status_code == 200, other_listed.text
    assert other_listed.json()["data"] == []
    assert other_listed.json()["meta"]["pagination"]["total"] == 0


async def test_analysis_list_filters_sorting_pagination_and_invalid_input(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area_one = await create_area(api_client, headers, name="Ikeja study area")
    area_two = await create_area(api_client, headers, name="Lekki phase one")
    bravo = await submit_analysis(api_client, headers, area_one["id"], "Bravo")
    alpha_failed = await submit_analysis(api_client, headers, area_one["id"], "Alpha")
    alpha_queued = await submit_analysis(api_client, headers, area_two["id"], "Alpha")
    # Terminal statuses free the concurrent quota for the fourth submission
    # and give the filters something to select.
    tied_created_at = datetime(2026, 12, 25, 12, tzinfo=UTC)
    await set_analysis_fields(
        integration_settings,
        bravo,
        name="Bravo",
        status="succeeded",
        created_at=tied_created_at,
    )
    await set_analysis_fields(
        integration_settings,
        alpha_failed,
        name="Alpha",
        status="failed",
        created_at=tied_created_at,
    )
    await set_analysis_fields(
        integration_settings,
        alpha_queued,
        name="Alpha",
        status="queued",
        created_at=tied_created_at,
    )
    charlie = await submit_analysis(api_client, headers, area_two["id"], "Charlie")
    await set_analysis_fields(
        integration_settings,
        charlie,
        name="Charlie",
        status="succeeded",
        created_at=datetime(2026, 12, 26, 12, tzinfo=UTC),
    )

    other_headers = await auth_headers(api_client, "other@example.com")
    other_area = await create_area(api_client, other_headers, name="Alpha")
    other_analysis = await submit_analysis(api_client, other_headers, other_area["id"], "Alpha")

    async def listed(
        params: dict[str, str | int],
        request_headers: dict[str, str] = headers,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        response = await api_client.get("/api/v1/analyses", params=params, headers=request_headers)
        assert response.status_code == 200, response.text
        body = response.json()
        return body["data"], body["meta"]["pagination"]

    async def listed_ids(
        params: dict[str, str | int],
        request_headers: dict[str, str] = headers,
    ) -> tuple[list[str], dict[str, Any]]:
        data, pagination = await listed(params, request_headers)
        return [item["id"] for item in data], pagination

    # Another user's analysis never enters the owner's pages or totals.
    ids, pagination = await listed_ids({}, other_headers)
    assert ids == [other_analysis]
    assert pagination == {"page": 1, "limit": 20, "total": 1, "totalPages": 1}

    tied = sorted([bravo, alpha_failed, alpha_queued])
    alphas = sorted([alpha_failed, alpha_queued])
    succeeded = sorted([bravo, charlie])
    expected_sorts = {
        "createdAt": [*tied, charlie],
        "-createdAt": [charlie, *reversed(tied)],
        "name": [*alphas, bravo, charlie],
        "-name": [charlie, bravo, *reversed(alphas)],
        "status": [alpha_failed, alpha_queued, *succeeded],
        "-status": [*reversed(succeeded), alpha_queued, alpha_failed],
    }
    for sort, expected_ids in expected_sorts.items():
        ids, pagination = await listed_ids({"sort": sort})
        assert ids == expected_ids, sort
        assert pagination == {"page": 1, "limit": 20, "total": 4, "totalPages": 1}
    # The default sort is -createdAt.
    ids, _ = await listed_ids({})
    assert ids == expected_sorts["-createdAt"]

    data, pagination = await listed({"status": "succeeded"})
    assert [item["id"] for item in data] == [charlie, bravo]
    assert all(item["status"] == "succeeded" for item in data)
    assert all(item["dataMode"] == "synthetic" for item in data)
    assert pagination["total"] == 2

    ids, pagination = await listed_ids({"areaId": area_one["id"], "sort": "name"})
    assert ids == [alpha_failed, bravo]
    assert pagination["total"] == 2

    ids, pagination = await listed_ids({"status": "succeeded", "areaId": area_two["id"]})
    assert ids == [charlie]
    assert pagination["total"] == 1

    # Filters matching nothing are empty 200s, including another user's
    # area, which must not be distinguishable from a missing one.
    empty_filter_params: list[dict[str, str | int]] = [
        {"status": "running"},
        {"areaId": str(other_area["id"])},
        {"areaId": str(uuid.uuid4())},
    ]
    for params in empty_filter_params:
        ids, pagination = await listed_ids(params)
        assert ids == [], params
        assert pagination == {"page": 1, "limit": 20, "total": 0, "totalPages": 0}

    first_page, pagination = await listed_ids({"sort": "name", "limit": 2, "page": 1})
    second_page, pagination = await listed_ids({"sort": "name", "limit": 2, "page": 2})
    assert first_page == alphas
    assert second_page == [bravo, charlie]
    assert pagination == {"page": 2, "limit": 2, "total": 4, "totalPages": 2}

    beyond, pagination = await listed_ids({"limit": 2, "page": 3})
    assert beyond == []
    assert pagination == {"page": 3, "limit": 2, "total": 4, "totalPages": 2}

    for limit in (1, 100):
        _, pagination = await listed_ids({"limit": limit})
        assert pagination["limit"] == limit

    invalid_params: list[tuple[dict[str, str | int], str]] = [
        ({"page": 0}, "page"),
        ({"page": 1_000_001}, "page"),
        ({"limit": 0}, "limit"),
        ({"limit": 101}, "limit"),
        ({"sort": "dataMode"}, "sort"),
        ({"sort": "created_at"}, "sort"),
        ({"status": "bogus"}, "status"),
        ({"status": "SUCCEEDED"}, "status"),
        ({"areaId": "not-a-uuid"}, "areaId"),
        ({"areaId": ""}, "areaId"),
    ]
    for params, field in invalid_params:
        response = await api_client.get("/api/v1/analyses", params=params, headers=headers)
        assert response.status_code == 400, (params, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        fields = {detail["field"] for detail in response.json()["error"]["details"]}
        assert field in fields, (params, fields)
