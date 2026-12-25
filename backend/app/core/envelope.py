import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from app.core.errors import AppError, ErrorCode
from app.core.logging import request_id_var
from app.core.pagination import PaginationMeta
from app.core.schemas import CamelModel


class PaginationMetaModel(CamelModel):
    page: Annotated[int, Field(description="Current page, starting at 1.", examples=[1])]
    limit: Annotated[int, Field(description="Maximum items per page.", examples=[20])]
    total: Annotated[int, Field(description="Total matching items.", examples=[2])]
    total_pages: Annotated[
        int, Field(description="Total pages at this limit; 0 when empty.", examples=[1])
    ]


class EnvelopeMeta(CamelModel):
    request_id: Annotated[
        str,
        Field(
            description="Matches the X-Request-Id response header and the server logs.",
            examples=["3fa85f64-5717-4562-b3fc-2c963f66afa6"],
        ),
    ]
    timestamp: Annotated[
        str,
        Field(
            description="When the response was produced, ISO 8601 UTC.",
            examples=["2026-12-24T18:31:00Z"],
        ),
    ]
    pagination: Annotated[
        PaginationMetaModel | None,
        Field(default=None, description="Present on list responses only."),
    ]


class Envelope[T](CamelModel):
    """Success envelope returned by every business endpoint."""

    success: Literal[True]
    data: T
    meta: EnvelopeMeta


class ErrorDetailModel(CamelModel):
    field: Annotated[
        str,
        Field(
            description="JSON field name the client sent, or body for the whole body.",
            examples=["geometry"],
        ),
    ]
    issue: Annotated[
        str,
        Field(description="What is wrong with the field.", examples=["Must be a string."]),
    ]


class ErrorBody(CamelModel):
    code: Annotated[
        ErrorCode,
        Field(description="Stable machine-readable code; branch on this, not the message."),
    ]
    message: Annotated[
        str,
        Field(
            description="Human-readable and safe to display; wording may change.",
            examples=["The requested resource was not found."],
        ),
    ]
    details: Annotated[
        list[ErrorDetailModel] | None,
        Field(default=None, description="Field-level detail; omitted when there is none."),
    ]


class ErrorEnvelope(CamelModel):
    """Error envelope returned by every business endpoint on failure."""

    success: Literal[False]
    error: ErrorBody
    meta: EnvelopeMeta


def error_response(description: str, headers: dict[str, Any] | None = None) -> dict[str, Any]:
    """OpenAPI responses entry for one error status."""
    entry: dict[str, Any] = {"model": ErrorEnvelope, "description": description}
    if headers:
        entry["headers"] = headers
    return entry


def forbidden_response(description: str) -> dict[str, Any]:
    return error_response(description)


def unauthorized_response(description: str) -> dict[str, Any]:
    return error_response(
        description,
        headers={
            "WWW-Authenticate": {
                "schema": {"type": "string", "example": "Bearer"},
                "description": "Authentication scheme the client should use.",
            }
        },
    )


def validation_response(description: str | None = None) -> dict[str, Any]:
    return error_response(
        description or "VALIDATION_ERROR: the request failed validation; details name the fields."
    )


def payload_too_large_response() -> dict[str, Any]:
    return error_response("PAYLOAD_TOO_LARGE: the request body exceeds the size limit.")


def unsupported_media_type_response() -> dict[str, Any]:
    return error_response("UNSUPPORTED_MEDIA_TYPE: Content-Type must be application/json.")


def internal_error_response() -> dict[str, Any]:
    return error_response("INTERNAL_ERROR: an unexpected error occurred.")


def rate_limited_response() -> dict[str, Any]:
    return error_response(
        "RATE_LIMITED: too many requests.",
        headers={
            "Retry-After": {
                "schema": {"type": "integer", "example": 60},
                "description": "Seconds to wait before retrying.",
            }
        },
    )


def _timestamp_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolve_request_id(request_id: str | None) -> str:
    return request_id or request_id_var.get() or str(uuid.uuid4())


def success_envelope(
    data: Any,
    request_id: str | None = None,
    pagination: PaginationMeta | None = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "requestId": _resolve_request_id(request_id),
        "timestamp": _timestamp_now(),
    }
    if pagination is not None:
        meta["pagination"] = pagination.as_dict()
    return {"success": True, "data": data, "meta": meta}


def error_envelope(error: AppError, request_id: str | None = None) -> dict[str, Any]:
    error_body: dict[str, Any] = {"code": error.code.value, "message": error.message}
    if error.details:
        error_body["details"] = [
            {"field": detail.field, "issue": detail.issue} for detail in error.details
        ]
    return {
        "success": False,
        "error": error_body,
        "meta": {
            "requestId": _resolve_request_id(request_id),
            "timestamp": _timestamp_now(),
        },
    }
