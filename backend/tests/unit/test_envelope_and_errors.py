from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.envelope import error_envelope, success_envelope
from app.core.errors import (
    ERROR_HTTP_STATUS,
    ErrorCode,
    ErrorDetail,
    InvalidGeometryError,
    NotFoundError,
    ValidationAppError,
)
from app.core.pagination import PaginationParams, pagination_meta
from app.main import create_app


def test_success_envelope_has_data_and_meta() -> None:
    envelope = success_envelope({"id": "abc"}, request_id="request-1")
    assert envelope["success"] is True
    assert envelope["data"] == {"id": "abc"}
    assert envelope["meta"]["requestId"] == "request-1"
    assert envelope["meta"]["timestamp"].endswith("Z")
    assert "pagination" not in envelope["meta"]


def test_list_envelope_includes_pagination_meta() -> None:
    meta = pagination_meta(PaginationParams(page=2, limit=20), total=45)
    envelope = success_envelope([], pagination=meta)
    assert envelope["data"] == []
    assert envelope["meta"]["pagination"] == {
        "page": 2,
        "limit": 20,
        "total": 45,
        "totalPages": 3,
    }


def test_error_envelope_carries_code_message_and_details() -> None:
    error = ValidationAppError(details=[ErrorDetail(field="name", issue="Field required")])
    envelope = error_envelope(error, request_id="request-2")
    assert envelope["success"] is False
    assert envelope["error"]["code"] == "VALIDATION_ERROR"
    assert envelope["error"]["details"] == [{"field": "name", "issue": "Field required"}]
    assert envelope["meta"]["requestId"] == "request-2"


def test_error_envelope_omits_details_when_none() -> None:
    envelope = error_envelope(NotFoundError())
    assert "details" not in envelope["error"]


def test_every_error_code_has_an_http_status() -> None:
    assert set(ERROR_HTTP_STATUS) == set(ErrorCode)


def test_error_subclasses_map_to_catalogue_statuses() -> None:
    assert InvalidGeometryError().http_status == 400
    assert NotFoundError().http_status == 404
    assert ValidationAppError().code is ErrorCode.VALIDATION_ERROR


def test_pagination_offset_and_total_pages() -> None:
    assert PaginationParams(page=3, limit=20).offset == 40
    assert pagination_meta(PaginationParams(page=1, limit=20), total=0).total_pages == 0


async def test_untranslated_integrity_error_returns_conflict_without_detail(
    settings: Settings,
) -> None:
    app = create_app(settings=settings, readiness_checks={})

    @app.post("/api/v1/probe-integrity")
    async def probe() -> dict[str, str]:
        raise IntegrityError("INSERT INTO areas ...", {}, Exception("secret-db-detail"))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post("/api/v1/probe-integrity")
    assert response.status_code == 409
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "CONFLICT"
    assert "secret-db-detail" not in response.text
