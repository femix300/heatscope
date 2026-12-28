import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from pydantic import ValidationError

from app.core.config import Settings
from app.core.pagination import MAX_PAGE, PaginationParams
from app.core.rate_limit import RateLimitDecision
from app.main import create_app
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.auth.schemas import AuthResponse, RegisterRequest, UserResponse


class _AllowAllRateLimiter:
    async def check(
        self, bucket: str, identity: str, limit: int, window_seconds: int
    ) -> RateLimitDecision:
        return RateLimitDecision(allowed=True, limit=limit, remaining=limit, retry_after_seconds=0)


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(
        settings=settings,
        readiness_checks={},
        rate_limiter=_AllowAllRateLimiter(),
    )


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as test_client:
        yield test_client


def _details(response: Response) -> dict[str, str]:
    body = cast("dict[str, Any]", response.json())
    return {detail["field"]: detail["issue"] for detail in body["error"]["details"]}


async def test_openapi_describes_envelope_errors_and_bearer(client: AsyncClient) -> None:
    response = await client.get("/openapi.json")
    assert response.status_code == 200
    spec = cast("dict[str, Any]", response.json())
    schemas = spec["components"]["schemas"]

    for name in (
        "Envelope_UserResponse_",
        "Envelope_AuthResponse_",
        "Envelope_AreaResponse_",
        "Envelope_list_AreaResponse__",
        "ErrorEnvelope",
        "ErrorBody",
        "PolygonGeometry",
        "RegisterRequest",
        "AreaCreate",
    ):
        assert name in schemas, name
    assert "HTTPValidationError" not in schemas
    assert schemas["ErrorEnvelope"]["properties"]["success"]["const"] is False
    assert schemas["Envelope_UserResponse_"]["properties"]["data"]["$ref"].endswith("/UserResponse")
    assert "METHOD_NOT_ALLOWED" in schemas["ErrorCode"]["enum"]

    bearer = spec["components"]["securitySchemes"]["BearerAuth"]
    assert bearer == {
        "type": "http",
        "description": bearer["description"],
        "scheme": "bearer",
        "bearerFormat": "JWT",
    }

    operations = {
        (method, path): operation
        for path, path_item in spec["paths"].items()
        for method, operation in path_item.items()
    }
    # Validation is 400 VALIDATION_ERROR here; 422 must not be advertised.
    for operation in operations.values():
        assert "422" not in operation["responses"]
        for status, described in operation["responses"].items():
            if status.startswith(("4", "5")):
                schema = described["content"]["application/json"]["schema"]
                assert schema["$ref"].endswith("/ErrorEnvelope"), (status, described)

    for key in (
        ("get", "/api/v1/auth/me"),
        ("post", "/api/v1/areas"),
        ("get", "/api/v1/areas"),
        ("get", "/api/v1/areas/{areaId}"),
        ("patch", "/api/v1/areas/{areaId}"),
        ("delete", "/api/v1/areas/{areaId}"),
        ("post", "/api/v1/analyses"),
        ("get", "/api/v1/analyses/{analysisId}"),
        ("get", "/api/v1/analyses/{analysisId}/results"),
    ):
        assert operations[key]["security"] == [{"BearerAuth": []}], key
    for key in (
        ("post", "/api/v1/auth/register"),
        ("post", "/api/v1/auth/login"),
        ("post", "/api/v1/auth/refresh"),
        ("post", "/api/v1/auth/logout"),
    ):
        assert "security" not in operations[key], key
    assert "cookie" in operations[("post", "/api/v1/auth/refresh")]["description"]
    assert "cookie" in operations[("post", "/api/v1/auth/logout")]["description"]

    geometry = schemas["AreaCreate"]["properties"]["geometry"]
    assert geometry["properties"]["type"]["const"] == "Polygon"
    assert geometry["additionalProperties"] is False
    position = geometry["properties"]["coordinates"]["items"]["items"]
    assert position["minItems"] == position["maxItems"] == 2
    assert schemas["AreaResponse"]["properties"]["geometry"]["$ref"].endswith("/PolygonGeometry")
    assert "displayName" in schemas["RegisterRequest"]["properties"]
    assert "202" in operations[("post", "/api/v1/analyses")]["responses"]
    analysis_properties = schemas["AnalysisResponse"]["properties"]
    assert "stage" in analysis_properties
    assert "progressPercent" not in analysis_properties
    assert "areaId" in schemas["AnalysisCreate"]["properties"]
    assert "dataMode" in schemas["AnalysisCreate"]["properties"]
    assert "display_name" not in schemas["RegisterRequest"]["properties"]

    parameters = {
        parameter["name"]: parameter
        for parameter in operations[("get", "/api/v1/areas")]["parameters"]
    }
    assert parameters["sort"]["schema"]["enum"] == [
        "createdAt",
        "-createdAt",
        "name",
        "-name",
    ]
    assert parameters["page"]["schema"]["maximum"] == MAX_PAGE


async def test_snake_case_request_fields_are_rejected(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "ada@example.com",
            "password": "correct horse battery staple",
            "display_name": "Ada",
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert _details(response) == {"display_name": "Unknown field."}

    with pytest.raises(ValidationError):
        RegisterRequest.model_validate(
            {"email": "ada@example.com", "password": "x" * 12, "display_name": "Ada"}
        )
    accepted = RegisterRequest.model_validate(
        {"email": "ada@example.com", "password": "x" * 12, "displayName": "Ada"}
    )
    assert accepted.display_name == "Ada"


def test_response_models_still_serialise_camel_case() -> None:
    now = datetime(2026, 12, 24, 18, 30, tzinfo=UTC)
    user = UserResponse(
        id=uuid.uuid4(),
        email="ada@example.com",
        display_name="Ada",
        role="user",
        created_at=now,
        updated_at=now,
    )
    body = AuthResponse(access_token="token", expires_in_seconds=900, user=user).model_dump(
        by_alias=True, mode="json"
    )
    assert body["accessToken"] == "token"
    assert body["expiresInSeconds"] == 900
    assert body["user"]["displayName"] == "Ada"
    assert body["user"]["createdAt"] == "2026-12-24T18:30:00Z"


async def test_method_not_allowed_keeps_allow_header(client: AsyncClient) -> None:
    response = await client.get("/api/v1/auth/login")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
    assert "POST" in response.headers["allow"]

    response = await client.put("/api/v1/areas")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
    assert "GET" in response.headers["allow"]
    assert "POST" in response.headers["allow"]


async def test_validation_details_name_fields_without_location(
    app: FastAPI, client: AsyncClient
) -> None:
    now = datetime(2026, 12, 24, 18, 30, tzinfo=UTC)

    async def fake_current_user() -> User:
        return User(
            id=uuid.uuid4(),
            email="ada@example.com",
            password_hash="unused",
            display_name=None,
            role="user",
            is_active=True,
            created_at=now,
            updated_at=now,
        )

    app.dependency_overrides[get_current_user] = fake_current_user

    query = await client.get("/api/v1/areas", params={"page": 0, "sort": "bogus"})
    assert query.status_code == 400
    details = _details(query)
    assert details["page"] == "Must be at least 1."
    assert details["sort"].startswith("Value must be")
    assert not any(field.startswith("query.") for field in details)

    path = await client.get("/api/v1/areas/not-a-uuid")
    assert path.status_code == 400
    assert _details(path) == {"areaId": "Must be a valid UUID."}


async def test_validation_messages_are_normalised(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register", json={"email": "nope", "password": "short"}
    )
    assert response.status_code == 400
    assert _details(response) == {
        "email": "Must be a valid email address.",
        "password": "Must be at least 12 characters.",
    }

    missing = await client.post("/api/v1/auth/login", json={})
    assert _details(missing) == {
        "email": "This field is required.",
        "password": "This field is required.",
    }

    not_an_object = await client.post("/api/v1/auth/login", json=["ada@example.com"])
    assert _details(not_an_object) == {"body": "Must be an object."}


async def test_malformed_json_names_the_body(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/login",
        content=b"{not json",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert _details(response) == {"body": "Request body must be valid JSON."}


async def test_wrong_content_type_is_415_on_body_endpoints(client: AsyncClient) -> None:
    for method, path in (
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/register"),
        ("POST", "/api/v1/areas"),
        ("PATCH", f"/api/v1/areas/{uuid.uuid4()}"),
    ):
        response = await client.request(
            method,
            path,
            content=b"email=ada@example.com",
            headers={"Content-Type": "text/plain"},
        )
        assert response.status_code == 415, (method, path, response.text)
        assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"

    # JSON media types with parameters or a +json suffix pass the gate and
    # fail validation instead.
    for content_type in ("application/json; charset=utf-8", "application/vnd.api+json"):
        response = await client.post(
            "/api/v1/auth/login", content=b"{}", headers={"Content-Type": content_type}
        )
        assert response.status_code == 400, content_type


async def test_no_body_endpoints_do_not_require_json(client: AsyncClient) -> None:
    refresh = await client.post("/api/v1/auth/refresh")
    assert refresh.status_code == 401
    assert refresh.json()["error"]["code"] == "UNAUTHORIZED"
    assert refresh.headers["www-authenticate"] == "Bearer"

    logout = await client.post("/api/v1/auth/logout")
    assert logout.status_code == 200
    assert logout.json()["data"]["message"] == "Logged out successfully."

    areas = await client.get("/api/v1/areas")
    assert areas.status_code == 401
    assert areas.headers["www-authenticate"] == "Bearer"


async def test_unauthorized_carries_bearer_challenge(client: AsyncClient) -> None:
    for headers in ({}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer"}):
        response = await client.get("/api/v1/auth/me", headers=headers)
        assert response.status_code == 401, headers
        assert response.json()["error"]["code"] == "UNAUTHORIZED"
        assert response.headers["www-authenticate"] == "Bearer"


def test_page_is_capped() -> None:
    assert PaginationParams(page=MAX_PAGE, limit=100).offset == (MAX_PAGE - 1) * 100
    with pytest.raises(ValidationError):
        PaginationParams(page=MAX_PAGE + 1)
