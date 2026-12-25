import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.errors import AppError
from app.core.logging import request_id_var
from app.core.pagination import PaginationMeta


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
