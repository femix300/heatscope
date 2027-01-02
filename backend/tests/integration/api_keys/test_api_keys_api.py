import csv
import hashlib
import io
from typing import Any, cast

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.modules.analyses.service import ExecutionOutcome
from tests.integration.analyses.test_analyses_api import execute_analysis, submit_payload
from tests.integration.areas.test_areas_api import auth_headers, create_area


async def create_key(
    client: AsyncClient, headers: dict[str, str], **overrides: Any
) -> dict[str, Any]:
    payload: dict[str, Any] = {"name": "Nightly export script"}
    payload.update(overrides)
    response = await client.post("/api/v1/api-keys", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return cast("dict[str, Any]", response.json()["data"])


async def test_key_lifecycle_create_list_revoke(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    created = await create_key(api_client, headers, expiresInDays=90)
    assert created["apiKey"].startswith(f"hs_live_{created['prefix']}_")
    assert created["expiresAt"] is not None
    assert created["createdAt"].endswith("Z")

    listed = await api_client.get("/api/v1/api-keys", headers=headers)
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]
    assert len(items) == 1
    assert items[0]["id"] == created["id"]
    assert items[0]["prefix"] == created["prefix"]
    assert items[0]["isActive"] is True
    assert items[0]["lastUsedAt"] is None
    assert items[0]["revokedAt"] is None
    assert "apiKey" not in items[0]
    assert created["apiKey"] not in listed.text

    other_headers = await auth_headers(api_client, "other@example.com")
    assert (await api_client.get("/api/v1/api-keys", headers=other_headers)).json()["data"] == []
    cross = await api_client.delete(f"/api/v1/api-keys/{created['id']}", headers=other_headers)
    assert cross.status_code == 404, cross.text

    revoked = await api_client.delete(f"/api/v1/api-keys/{created['id']}", headers=headers)
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["data"]["message"] == "API key revoked successfully."
    again = await api_client.delete(f"/api/v1/api-keys/{created['id']}", headers=headers)
    assert again.status_code == 200, again.text

    items = (await api_client.get("/api/v1/api-keys", headers=headers)).json()["data"]
    assert items[0]["isActive"] is False
    assert items[0]["revokedAt"] is not None

    unauthenticated = await api_client.get("/api/v1/api-keys")
    assert unauthenticated.status_code == 401
    # An API key cannot manage keys, even its own.
    key_only = await api_client.get("/api/v1/api-keys", headers={"X-API-Key": created["apiKey"]})
    assert key_only.status_code == 401


async def test_key_validation_and_active_cap(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    for payload in (
        {"name": "   "},
        {"name": "x" * 121},
        {"name": "bad\x01name"},
        {"name": "Script", "expiresInDays": 0},
        {"name": "Script", "expiresInDays": 366},
        {"name": "Script", "expiresInDays": None},
        {"name": "Script", "unknown": True},
    ):
        response = await api_client.post("/api/v1/api-keys", json=payload, headers=headers)
        assert response.status_code == 400, (payload, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"

    created = [await create_key(api_client, headers, name=f"Key {index}") for index in range(10)]
    over_cap = await api_client.post(
        "/api/v1/api-keys", json={"name": "One too many"}, headers=headers
    )
    assert over_cap.status_code == 409, over_cap.text
    assert over_cap.json()["error"]["code"] == "LIMIT_EXCEEDED"

    await api_client.delete(f"/api/v1/api-keys/{created[0]['id']}", headers=headers)
    await create_key(api_client, headers, name="Replacement")


async def test_only_the_hash_is_stored(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    created = await create_key(api_client, headers)

    engine = create_async_engine(integration_settings.database_url)
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                text("SELECT prefix, key_hash FROM api_keys WHERE id = :id"),
                {"id": created["id"]},
            )
        ).one()
    await engine.dispose()
    assert row.prefix == created["prefix"]
    assert row.key_hash == hashlib.sha256(created["apiKey"].encode()).hexdigest()
    assert created["apiKey"] not in row.key_hash


async def test_api_key_reads_analyses_and_exports(
    api_client: AsyncClient, integration_settings: Settings
) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    area = await create_area(api_client, headers)
    submitted = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area["id"]), headers=headers
    )
    assert submitted.status_code == 202, submitted.text
    analysis_id = submitted.json()["data"]["id"]

    created = await create_key(api_client, headers)
    key_headers = {"X-API-Key": created["apiKey"]}

    early = await api_client.get(f"/api/v1/analyses/{analysis_id}/export", headers=key_headers)
    assert early.status_code == 409, early.text
    assert early.json()["error"]["code"] == "INVALID_STATE"

    outcome = await execute_analysis(integration_settings, analysis_id)
    assert outcome is ExecutionOutcome.SUCCEEDED

    listed = await api_client.get("/api/v1/analyses", headers=key_headers)
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["data"]] == [analysis_id]

    fetched = await api_client.get(f"/api/v1/analyses/{analysis_id}", headers=key_headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["data"]["status"] == "succeeded"

    results = await api_client.get(f"/api/v1/analyses/{analysis_id}/results", headers=key_headers)
    assert results.status_code == 200, results.text
    assert results.json()["data"]["provenance"]["containsSynthetic"] is True

    exported_json = await api_client.get(
        f"/api/v1/analyses/{analysis_id}/export", headers=key_headers
    )
    assert exported_json.status_code == 200, exported_json.text
    assert exported_json.headers["content-disposition"] == (
        f'attachment; filename="heatscope-analysis-{analysis_id}.json"'
    )
    document = exported_json.json()
    assert set(document) == {"analysis", "statistics", "provenance", "cells"}
    assert document["analysis"]["id"] == analysis_id
    assert document["provenance"]["containsSynthetic"] is True
    assert len(document["cells"]) == document["statistics"]["cellCount"]
    assert document["cells"][0]["containsSynthetic"] is True

    exported_csv = await api_client.get(
        f"/api/v1/analyses/{analysis_id}/export",
        params={"format": "csv"},
        headers=key_headers,
    )
    assert exported_csv.status_code == 200, exported_csv.text
    assert exported_csv.headers["content-type"].startswith("text/csv")
    assert exported_csv.headers["content-disposition"] == (
        f'attachment; filename="heatscope-analysis-{analysis_id}.csv"'
    )
    rows = list(csv.reader(io.StringIO(exported_csv.text)))
    assert ["# containsSynthetic", "true"] in rows
    assert ["# dataMode", "synthetic"] in rows
    header_index = next(index for index, row in enumerate(rows) if row[:1] == ["cellIndex"])
    assert len(rows) - header_index - 1 == document["statistics"]["cellCount"]

    invalid_format = await api_client.get(
        f"/api/v1/analyses/{analysis_id}/export",
        params={"format": "xml"},
        headers=key_headers,
    )
    assert invalid_format.status_code == 400, invalid_format.text
    assert invalid_format.json()["error"]["code"] == "VALIDATION_ERROR"

    # The key is read-only: writes and key management still need a bearer.
    write = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area["id"]), headers=key_headers
    )
    assert write.status_code == 401, write.text

    # Both credentials together are a client error, not a fallback.
    both = await api_client.get("/api/v1/analyses", headers={**headers, **key_headers})
    assert both.status_code == 400, both.text
    assert both.json()["error"]["code"] == "VALIDATION_ERROR"

    listed_keys = (await api_client.get("/api/v1/api-keys", headers=headers)).json()["data"]
    assert listed_keys[0]["lastUsedAt"] is not None


async def test_revoked_and_malformed_keys_are_rejected(api_client: AsyncClient) -> None:
    headers = await auth_headers(api_client, "owner@example.com")
    created = await create_key(api_client, headers)
    await api_client.delete(f"/api/v1/api-keys/{created['id']}", headers=headers)

    for raw in (created["apiKey"], "hs_live_nope", f"hs_live_{created['prefix']}_{'a' * 43}"):
        response = await api_client.get("/api/v1/analyses", headers={"X-API-Key": raw})
        assert response.status_code == 401, (raw, response.text)
        assert response.json()["error"]["code"] == "UNAUTHORIZED"

    # Another user's key sees only its owner's analyses: an empty list,
    # and the owner's analysis is a 404 under it.
    area = await create_area(api_client, headers)
    submitted = await api_client.post(
        "/api/v1/analyses", json=submit_payload(area["id"]), headers=headers
    )
    analysis_id = submitted.json()["data"]["id"]
    other_headers = await auth_headers(api_client, "other@example.com")
    other_key = await create_key(api_client, other_headers)
    other_key_headers = {"X-API-Key": other_key["apiKey"]}
    assert (await api_client.get("/api/v1/analyses", headers=other_key_headers)).json()[
        "data"
    ] == []
    cross = await api_client.get(f"/api/v1/analyses/{analysis_id}", headers=other_key_headers)
    assert cross.status_code == 404
    cross_export = await api_client.get(
        f"/api/v1/analyses/{analysis_id}/export", headers=other_key_headers
    )
    assert cross_export.status_code == 404
