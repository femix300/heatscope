import json
import logging
import re
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from app.core.config import LogFormat, Settings

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

REDACTED = "[redacted]"

_STANDARD_RECORD_FIELDS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)

# Key tokens whose values never reach a log line, per docs/SECURITY.md. A
# hashed email is the one deliberate exception: it is how login failures and
# rate-limit hits are correlated without logging the address itself.
_SENSITIVE_KEY_TOKENS = frozenset(
    {
        "authorization",
        "cookie",
        "credential",
        "credentials",
        "email",
        "hash",
        "key",
        "passwd",
        "password",
        "pwd",
        "secret",
        "token",
    }
)
_ALLOWED_KEYS = frozenset({"email_hash", "hashed_email"})

_ARGON2_PATTERN = re.compile(r"\$argon2(?:id|i|d)\$[^\s'\"]+")
_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_KEY_VALUE_PATTERN = re.compile(
    r"(?i)(['\"]?\b(?:password|passwd|pwd|access_token|refresh_token|token|"
    r"authorization|cookie|secret|api[_-]?key|password_hash|token_hash|hash|"
    r"email)['\"]?\s*[:=]\s*)(?:'[^']*'|\"[^\"]*\"|[^\s,;&}\]]+)"
)
_API_KEY_PATTERN = re.compile(r"\bhs_live_[A-Za-z0-9_-]+\b")
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def _is_sensitive_key(key: str) -> bool:
    normalised = key.lower()
    if normalised in _ALLOWED_KEYS:
        return False
    return any(token in _SENSITIVE_KEY_TOKENS for token in re.split(r"[^a-z0-9]+", normalised))


def redact_text(text: str) -> str:
    """Strip credential-shaped substrings from free text.

    Structured fields are redacted by key; this covers the shapes that leak
    through messages and exception strings: bound-parameter dumps, headers,
    hashes, tokens, and email addresses.
    """
    text = _ARGON2_PATTERN.sub(REDACTED, text)
    text = _BEARER_PATTERN.sub(f"Bearer {REDACTED}", text)
    text = _JWT_PATTERN.sub(REDACTED, text)
    text = _API_KEY_PATTERN.sub(REDACTED, text)
    text = _KEY_VALUE_PATTERN.sub(rf"\g<1>{REDACTED}", text)
    return _EMAIL_PATTERN.sub(REDACTED, text)


def redact_value(key: str, value: Any) -> Any:
    if _is_sensitive_key(key):
        return REDACTED
    if isinstance(value, dict):
        return {
            str(item_key): redact_value(str(item_key), item) for item_key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_value(key, item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def _safe_exception(record: logging.LogRecord) -> str | None:
    """Exception type and stack frames, never the exception message.

    str(exc) is where SQLAlchemy puts bound parameters (email, password
    hash, token hash), so the message is dropped entirely rather than
    pattern-matched; the frames keep the log debuggable.
    """
    if not record.exc_info or record.exc_info[0] is None:
        return None
    exception_type = record.exc_info[0]
    lines = [f"{exception_type.__module__}.{exception_type.__qualname__}"]
    if record.exc_info[2] is not None:
        for frame in traceback.extract_tb(record.exc_info[2]):
            lines.append(f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}')
            if frame.line:
                lines.append(f"    {frame.line.strip()}")
    return "\n".join(lines)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class RedactingFilter(logging.Filter):
    """Redact secrets and PII from every record before any handler emits it.

    Enforced here, in the logging configuration, so a call site that logs a
    sensitive field by mistake still cannot leak it (docs/SECURITY.md).
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            rendered = record.getMessage()
            redacted = redact_text(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        for key, value in list(record.__dict__.items()):
            if key not in _STANDARD_RECORD_FIELDS and key != "request_id":
                setattr(record, key, redact_value(key, value))
        return True


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": redact_text(str(getattr(record, "event", record.getMessage()))),
        }
        request_id = getattr(record, "request_id", None)
        if request_id:
            payload["request_id"] = request_id
        for key, value in record.__dict__.items():
            if key not in _STANDARD_RECORD_FIELDS and key not in payload and key != "request_id":
                payload[key] = redact_value(key, value)
        exception = _safe_exception(record)
        if exception is not None:
            payload["exception"] = exception
        return json.dumps(payload, default=str)


class ConsoleLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # The stock formatter appends str(exc) via exc_text; swap it for the
        # same message-free rendering the JSON formatter uses.
        exc_info, exc_text, stack_info = record.exc_info, record.exc_text, record.stack_info
        record.exc_info = record.exc_text = record.stack_info = None
        try:
            rendered = super().format(record)
        finally:
            record.exc_info, record.exc_text, record.stack_info = exc_info, exc_text, stack_info
        exception = _safe_exception(record)
        if exception is not None:
            rendered = f"{rendered}\n{exception}"
        return redact_text(rendered)


def configure_logging(settings: Settings) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RequestIdFilter())
    handler.addFilter(RedactingFilter())
    if settings.effective_log_format is LogFormat.JSON:
        handler.setFormatter(JsonLogFormatter())
    else:
        handler.setFormatter(ConsoleLogFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level.value)
    for noisy_logger in ("uvicorn.access", "celery.app.trace"):
        logging.getLogger(noisy_logger).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
