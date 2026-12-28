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
