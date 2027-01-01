from typing import Any, cast

from httpx import AsyncClient

from app.core.config import Settings
from app.db.session import create_engine, create_session_factory
from app.modules.monitoring.dependencies import build_monitoring_service
from app.modules.monitoring.repository import SqlAlchemyMonitoringRepository
from tests.integration.areas.test_areas_api import auth_headers, create_area


def rule_payload(area_id: str, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "Ikeja heat watch",
        "areaId": area_id,
        "thresholdCelsius": -20,
        "dataMode": "synthetic",
        "windowDays": 3,
    }
    payload.update(overrides)
    return payload


async def create_rule(
    client: AsyncClient, headers: dict[str, str], area_id: str, **overrides: Any
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/monitoring-rules",
        json=rule_payload(area_id, **overrides),
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return cast("dict[str, Any]", response.json()["data"])


async def test_rule_crud_defaults_and_owner_scope(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    created = await create_rule(api_client, headers, area["id"])
    assert created["metric"] == "mean_temperature"
    assert created["operator"] == "gt"
    assert created["resolutionMeters"] == 500
    assert created["cooldownMinutes"] == 360
    assert created["isActive"] is True
    assert created["areaName"] == "Ikeja study area"
    assert created["lastEvaluatedAt"] is None

    other_headers = await auth_headers(api_client, "other@example.com")
    attempts: list[tuple[str, dict[str, Any]]] = [
        ("get", {}),
        ("patch", {"json": {"name": "Hijacked"}}),
        ("delete", {}),
        ("post", {}),
    ]
    for method, kwargs in attempts:
        path = f"/api/v1/monitoring-rules/{created['id']}"
        if method == "post":
            path = f"{path}/evaluate"
        response = await getattr(api_client, method)(path, headers=other_headers, **kwargs)
        assert response.status_code == 404, (method, response.text)

    listed = await api_client.get(
        "/api/v1/monitoring-rules",
        params={"isActive": "true", "areaId": area["id"], "sort": "name"},
        headers=headers,
    )
    assert listed.status_code == 200, listed.text
    assert [rule["id"] for rule in listed.json()["data"]] == [created["id"]]
    assert listed.json()["meta"]["pagination"]["total"] == 1

    updated = await api_client.patch(
        f"/api/v1/monitoring-rules/{created['id']}",
        json={"name": "Renamed watch", "isActive": False},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["name"] == "Renamed watch"
    assert updated.json()["data"]["isActive"] is False

    deleted = await api_client.delete(f"/api/v1/monitoring-rules/{created['id']}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"]["message"] == "Monitoring rule deleted successfully."
    missing = await api_client.get(f"/api/v1/monitoring-rules/{created['id']}", headers=headers)
    assert missing.status_code == 404


async def test_rule_validation_and_other_users_area(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    other_headers = await auth_headers(api_client, "other@example.com")

    other_area = await api_client.post(
        "/api/v1/monitoring-rules",
        json=rule_payload(area["id"]),
        headers=other_headers,
    )
    assert other_area.status_code == 404, other_area.text

    invalid_cases: list[dict[str, Any]] = [
        {"thresholdCelsius": 61},
        {"windowDays": 32},
        {"resolutionMeters": 50},
        {"cooldownMinutes": 10081},
        {"metric": "median_temperature"},
        {"unknown": True},
    ]
    for overrides in invalid_cases:
        response = await api_client.post(
            "/api/v1/monitoring-rules",
            json=rule_payload(area["id"], **overrides),
            headers=headers,
        )
        assert response.status_code == 400, (overrides, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    unauthenticated = await api_client.get("/api/v1/monitoring-rules")
    assert unauthenticated.status_code == 401


async def test_evaluate_breach_dedupe_alerts_and_read_flow(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    rule = await create_rule(api_client, headers, area["id"])

    evaluated = await api_client.post(
        f"/api/v1/monitoring-rules/{rule['id']}/evaluate", headers=headers
    )
    assert evaluated.status_code == 200, evaluated.text
    data = evaluated.json()["data"]
    assert data["evaluation"]["conditionMet"] is True
    assert data["evaluation"]["alertCreated"] is True
    assert data["evaluation"]["suppressedReason"] == "none"
    assert data["evaluation"]["provenance"]["containsSynthetic"] is True
    assert data["rule"]["lastConditionMet"] is True
    alert_id = data["evaluation"]["alertId"]

    again = await api_client.post(
        f"/api/v1/monitoring-rules/{rule['id']}/evaluate", headers=headers
    )
    assert again.status_code == 200, again.text
    assert again.json()["data"]["evaluation"]["alertCreated"] is False
    assert again.json()["data"]["evaluation"]["suppressedReason"] == "duplicate_window"
    assert again.json()["data"]["evaluation"]["alertId"] == alert_id

    unread = await api_client.get("/api/v1/alerts/unread-count", headers=headers)
    assert unread.json()["data"] == {"unreadCount": 1}
    alerts = await api_client.get(
        "/api/v1/alerts",
        params={"read": "false", "ruleId": rule["id"]},
        headers=headers,
    )
    assert alerts.status_code == 200, alerts.text
    assert len(alerts.json()["data"]) == 1
    alert = alerts.json()["data"][0]
    assert alert["containsSynthetic"] is True
    assert alert["resolutionMeters"] == 500
    assert alert["ruleName"] == "Ikeja heat watch"
    assert alert["areaName"] == "Ikeja study area"
    assert alert["isRead"] is False

    other_headers = await auth_headers(api_client, "other@example.com")
    other_read = await api_client.patch(f"/api/v1/alerts/{alert_id}/read", headers=other_headers)
    assert other_read.status_code == 404

    read = await api_client.patch(f"/api/v1/alerts/{alert_id}/read", headers=headers)
    assert read.status_code == 200, read.text
    assert read.json()["data"]["isRead"] is True
    assert read.json()["data"]["readAt"] is not None
    read_again = await api_client.patch(f"/api/v1/alerts/{alert_id}/read", headers=headers)
    assert read_again.json()["data"]["readAt"] == read.json()["data"]["readAt"]

    marked = await api_client.post("/api/v1/alerts/mark-all-read", headers=headers)
    assert marked.json()["data"] == {"message": "Alerts marked as read.", "updatedCount": 0}
    unread = await api_client.get("/api/v1/alerts/unread-count", headers=headers)
    assert unread.json()["data"] == {"unreadCount": 0}


async def test_inactive_rule_evaluate_returns_invalid_state(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    rule = await create_rule(api_client, headers, area["id"], isActive=False)
    response = await api_client.post(
        f"/api/v1/monitoring-rules/{rule['id']}/evaluate", headers=headers
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "INVALID_STATE"


async def test_deleted_area_cascades_rules_and_alerts(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    rule = await create_rule(api_client, headers, area["id"])
    evaluated = await api_client.post(
        f"/api/v1/monitoring-rules/{rule['id']}/evaluate", headers=headers
    )
    assert evaluated.status_code == 200, evaluated.text

    deleted = await api_client.delete(f"/api/v1/areas/{area['id']}", headers=headers)
    assert deleted.status_code == 200, deleted.text
    rules = await api_client.get("/api/v1/monitoring-rules", headers=headers)
    assert rules.json()["data"] == []
    alerts = await api_client.get("/api/v1/alerts", headers=headers)
    assert alerts.json()["data"] == []

    engine = create_engine(integration_settings)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            service = build_monitoring_service(session, integration_settings)
            try:
                counts = await service.evaluate_active_rules()
            finally:
                await service.aclose()
    finally:
        await engine.dispose()
    assert counts.evaluated == 0
    assert counts.failed == 0


async def test_active_rule_cap_and_activation(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    for index in range(20):
        await create_rule(api_client, headers, area["id"], name=f"Watch {index}")
    over_cap = await api_client.post(
        "/api/v1/monitoring-rules", json=rule_payload(area["id"]), headers=headers
    )
    assert over_cap.status_code == 409, over_cap.text
    assert over_cap.json()["error"]["code"] == "LIMIT_EXCEEDED"
    inactive = await create_rule(api_client, headers, area["id"], isActive=False)
    activate = await api_client.patch(
        f"/api/v1/monitoring-rules/{inactive['id']}",
        json={"isActive": True},
        headers=headers,
    )
    assert activate.status_code == 409, activate.text
    assert activate.json()["error"]["code"] == "LIMIT_EXCEEDED"


async def test_grid_feasibility_and_explicit_null_cooldown(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    big_area = await api_client.post(
        "/api/v1/areas",
        json={
            "name": "Wide study area",
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [3.0, 6.2],
                        [3.4, 6.2],
                        [3.4, 6.6],
                        [3.0, 6.6],
                        [3.0, 6.2],
                    ]
                ],
            },
        },
        headers=headers,
    )
    assert big_area.status_code == 201, big_area.text
    infeasible = await api_client.post(
        "/api/v1/monitoring-rules",
        json=rule_payload(big_area.json()["data"]["id"], resolutionMeters=100),
        headers=headers,
    )
    assert infeasible.status_code == 400, infeasible.text
    details = infeasible.json()["error"]["details"]
    assert details[0]["field"] == "resolutionMeters"

    area = await create_area(api_client, headers)
    null_cooldown = await api_client.post(
        "/api/v1/monitoring-rules",
        json=rule_payload(area["id"], cooldownMinutes=None),
        headers=headers,
    )
    assert null_cooldown.status_code == 400, null_cooldown.text


async def test_no_body_action_endpoints_reject_bodies(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    rule = await create_rule(api_client, headers, area["id"])
    evaluated = await api_client.post(
        f"/api/v1/monitoring-rules/{rule['id']}/evaluate", json={}, headers=headers
    )
    assert evaluated.status_code == 400, evaluated.text
    assert evaluated.json()["error"]["details"][0]["field"] == "body"

    ok = await api_client.post(f"/api/v1/monitoring-rules/{rule['id']}/evaluate", headers=headers)
    assert ok.status_code == 200, ok.text
    alert_id = ok.json()["data"]["evaluation"]["alertId"]
    read = await api_client.patch(
        f"/api/v1/alerts/{alert_id}/read", json={"isRead": True}, headers=headers
    )
    assert read.status_code == 400, read.text
    mark_all = await api_client.post("/api/v1/alerts/mark-all-read", json={}, headers=headers)
    assert mark_all.status_code == 400, mark_all.text
    deleted = await api_client.request(
        "DELETE", f"/api/v1/monitoring-rules/{rule['id']}", json={}, headers=headers
    )
    assert deleted.status_code == 400, deleted.text


async def test_resolution_change_is_a_new_alert_identity(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    rule = await create_rule(api_client, headers, area["id"])
    first = await api_client.post(
        f"/api/v1/monitoring-rules/{rule['id']}/evaluate", headers=headers
    )
    assert first.json()["data"]["evaluation"]["alertCreated"] is True
    updated = await api_client.patch(
        f"/api/v1/monitoring-rules/{rule['id']}",
        json={"resolutionMeters": 600},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    second = await api_client.post(
        f"/api/v1/monitoring-rules/{rule['id']}/evaluate", headers=headers
    )
    assert second.json()["data"]["evaluation"]["alertCreated"] is True
    alerts = await api_client.get("/api/v1/alerts", headers=headers)
    assert alerts.json()["meta"]["pagination"]["total"] == 2
    assert sorted(alert["resolutionMeters"] for alert in alerts.json()["data"]) == [500, 600]


async def test_scheduled_batch_and_overlap_lock(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    for index in range(3):
        await create_rule(api_client, headers, area["id"], name=f"Scheduled {index}")
    batched = integration_settings.model_copy(update={"monitoring_evaluation_batch_size": 2})
    engine = create_engine(batched)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            holder = SqlAlchemyMonitoringRepository(session)
            assert await holder.acquire_scheduled_lock() is True
            try:
                service = build_monitoring_service(session, batched)
                try:
                    overlapped = await service.evaluate_active_rules()
                finally:
                    await service.aclose()
            finally:
                await holder.release_scheduled_lock()
        assert overlapped.evaluated == 0
        assert overlapped.skipped == 1

        async with session_factory() as session:
            service = build_monitoring_service(session, batched)
            try:
                first = await service.evaluate_active_rules()
                second = await service.evaluate_active_rules()
            finally:
                await service.aclose()
        assert first.evaluated == 2
        assert second.evaluated == 2
    finally:
        await engine.dispose()
    rules = await api_client.get("/api/v1/monitoring-rules", headers=headers)
    assert all(rule["lastEvaluatedAt"] is not None for rule in rules.json()["data"])
