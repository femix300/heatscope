import io
import json
import logging
import sys
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError
from starlette.requests import Request

from app.core.config import Settings
from app.core.logging import (
    ConsoleLogFormatter,
    JsonLogFormatter,
    RedactingFilter,
    configure_logging,
)
from app.core.middleware import RequestLoggingMiddleware
from app.main import _handle_integrity_error, _handle_unhandled_exception

SECRET_EMAIL = "ada@example.com"
SECRET_HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"
SECRET_TOKEN = "refresh-token-value-123"


def make_record(**extra: Any) -> logging.LogRecord:
    record = logging.LogRecord(
        name="app.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg=str(extra.pop("msg", "test_event")),
        args=(),
        exc_info=extra.pop("exc_info", None),
    )
    record.event = extra.pop("event", "test_event")
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_formatter_redacts_sensitive_fields() -> None:
    record = make_record(
        password="hunter2-hunter2",
        password_hash=SECRET_HASH,
        token=SECRET_TOKEN,
        refresh_token=SECRET_TOKEN,
        authorization=f"Bearer {SECRET_TOKEN}",
        cookie=f"heatscope_refresh={SECRET_TOKEN}",
        secret="jwt-secret-value",
        api_key="hs_live_123",
        email=SECRET_EMAIL,
        email_hash="a" * 64,
        user_id="9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
        nested={"password": "hunter2-hunter2", "path": "/api/v1/auth/login"},
        attempts=[{"token": SECRET_TOKEN}],
    )
    payload = json.loads(JsonLogFormatter().format(record))
    rendered = json.dumps(payload)
    for secret in ("hunter2-hunter2", SECRET_HASH, SECRET_TOKEN, SECRET_EMAIL, "hs_live_123"):
        assert secret not in rendered
    assert payload["password"] == "[redacted]"
    assert payload["nested"] == {"password": "[redacted]", "path": "/api/v1/auth/login"}
    assert payload["attempts"] == [{"token": "[redacted]"}]
    # The hashed email is the deliberate exception used to correlate failures.
    assert payload["email_hash"] == "a" * 64
    assert payload["user_id"] == "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"


def test_redacting_filter_redacts_message_and_fields() -> None:
    record = make_record(
        msg=f"login for {SECRET_EMAIL} with Bearer {SECRET_TOKEN} password=hunter2",
        email=SECRET_EMAIL,
    )
    assert RedactingFilter().filter(record) is True
    assert SECRET_EMAIL not in record.getMessage()
    assert SECRET_TOKEN not in record.getMessage()
    assert "hunter2" not in record.getMessage()
    assert vars(record)["email"] == "[redacted]"


def _integrity_error_with_bound_parameters() -> IntegrityError:
    # Mirrors what SQLAlchemy raises on a duplicate registration: str(exc)
    # embeds the bound parameters, credentials included.
    return IntegrityError(
        "INSERT INTO users (email, password_hash) VALUES ($1, $2)",
        {"email": SECRET_EMAIL, "password_hash": SECRET_HASH},
        Exception(f"duplicate key value violates unique constraint for {SECRET_EMAIL}"),
    )


@pytest.mark.parametrize("formatter", [JsonLogFormatter(), ConsoleLogFormatter("%(message)s")])
def test_exception_log_has_no_bound_parameters(formatter: logging.Formatter) -> None:
    error = _integrity_error_with_bound_parameters()
    try:
        raise error
    except IntegrityError:
        record = make_record(
            msg="integrity_error",
            event="integrity_error",
            exc_info=sys.exc_info(),
        )
    rendered = formatter.format(record)
    assert "IntegrityError" in rendered
    assert SECRET_EMAIL not in rendered
    assert SECRET_HASH not in rendered
    assert "INSERT INTO" not in rendered
    assert "duplicate key" not in rendered


def _request(path: str = "/api/v1/auth/register") -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": [],
            "state": {},
        }
    )


async def test_central_handlers_log_type_without_bound_parameters(
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = _integrity_error_with_bound_parameters()
    with caplog.at_level(logging.ERROR, logger="app.main"):
        response = await _handle_integrity_error(_request(), error)
        unhandled = await _handle_unhandled_exception(
            _request("/api/v1/areas"), RuntimeError(f"boom for {SECRET_EMAIL} {SECRET_HASH}")
        )
    assert response.status_code == 409
    assert unhandled.status_code == 500
    for record in caplog.records:
        for formatter in (JsonLogFormatter(), ConsoleLogFormatter("%(message)s")):
            rendered = formatter.format(record)
            assert SECRET_EMAIL not in rendered
            assert SECRET_HASH not in rendered
    events = {vars(record)["event"]: vars(record) for record in caplog.records}
    assert events["integrity_error"]["exception_type"] == "IntegrityError"
    assert events["integrity_error"]["path"] == "/api/v1/auth/register"
    assert events["unhandled_exception"]["exception_type"] == "RuntimeError"


async def test_request_log_redacts_sensitive_query_params(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    from httpx import ASGITransport, AsyncClient
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def ok(request: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    app = Starlette(routes=[Route("/api/v1/areas", ok, methods=["GET"])])
    app.add_middleware(RequestLoggingMiddleware, settings=settings)
    query = (
        "token=aaa&access_token=bbb&refresh_token=ccc&api_key=ddd&key=eee"
        "&password=fff&secret=ggg&code=hhh&email=ada@example.com&page=2"
    )
    with caplog.at_level(logging.INFO, logger="app.http"):
        transport = ASGITransport(app=app, client=("127.0.0.1", 12345))
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            assert (await client.get(f"/api/v1/areas?{query}")).status_code == 200
    records = [r for r in caplog.records if vars(r).get("event") == "http_request_completed"]
    assert len(records) == 1
    logged_query = vars(records[0])["query"]
    for secret in ("aaa", "bbb", "ccc", "ddd", "eee", "fff", "ggg", "hhh", SECRET_EMAIL):
        assert secret not in logged_query
    assert logged_query.count("redacted") == 9
    assert "page=2" in logged_query


def test_configure_logging_installs_redaction(settings: Settings) -> None:
    configure_logging(settings)
    handler = logging.getLogger().handlers[0]
    assert any(isinstance(item, RedactingFilter) for item in handler.filters)
    stream = io.StringIO()
    assert isinstance(handler, logging.StreamHandler)
    handler.setStream(stream)
    logging.getLogger("app.test").warning(
        "login_failed", extra={"event": "login_failed", "email": SECRET_EMAIL}
    )
    handler.flush()
    assert SECRET_EMAIL not in stream.getvalue()
