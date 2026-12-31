from fastapi import Request

from app.core.errors import ErrorDetail, UnsupportedMediaTypeError, ValidationAppError


async def require_json_content_type(request: Request) -> None:
    # A route dependency, not middleware, so only endpoints that take a JSON
    # body declare it and no-body endpoints stay unaffected. Dependencies run
    # before body validation, so a wrong type is 415 rather than a 400 parse
    # failure.
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json" and not (
        media_type.startswith("application/") and media_type.endswith("+json")
    ):
        raise UnsupportedMediaTypeError("Content-Type must be application/json.")


async def require_empty_body(request: Request) -> None:
    # Action endpoints take no body; silently ignoring one hides client
    # bugs such as posting a payload the endpoint never reads.
    if (await request.body()).strip():
        raise ValidationAppError(
            details=[ErrorDetail(field="body", issue="This endpoint does not accept a body.")]
        )
