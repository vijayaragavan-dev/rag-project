"""Structured application logging and request correlation."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Mapping
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import IO, Final

from app.core.config import LogFormat, Settings

REDACTED: Final = "[REDACTED]"
REQUEST_ID_FIELD: Final = "request_id"

_HANDLER_NAME: Final = "enterprise_ai_structured"
_REQUEST_ID: ContextVar[str | None] = ContextVar("request_id", default=None)

# Attributes the logging module owns; everything else on a record is an event field.
_STANDARD_RECORD_ATTRIBUTES: Final[frozenset[str]] = frozenset(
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
        "stacklevel",
        "taskName",
        "thread",
        "threadName",
    }
)

# Key-name fragments whose values must never reach a log sink.
_SENSITIVE_KEY_PATTERNS: Final[tuple[str, ...]] = (
    "authorization",
    "cookie",
    "api_key",
    "password",
    "secret",
    "token",
    "database_url",
    "dsn",
)


def set_request_id(request_id: str) -> Token[str | None]:
    """Bind the request ID to the current context."""
    return _REQUEST_ID.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore the previous request ID context."""
    _REQUEST_ID.reset(token)


def get_request_id() -> str | None:
    """Return the request ID bound to the current context, if any."""
    return _REQUEST_ID.get()


def _normalize_key(key: str) -> str:
    return key.strip().lower().replace("-", "_")


def _is_sensitive_key(key: str) -> bool:
    normalized = _normalize_key(key)
    return any(
        normalized == pattern or normalized.endswith(f"_{pattern}")
        for pattern in _SENSITIVE_KEY_PATTERNS
    )


def _redact_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {
            str(key): REDACTED if _is_sensitive_key(str(key)) else _redact_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [_redact_value(item) for item in value]
    return value


class SensitiveDataFilter(logging.Filter):
    """Defense-in-depth redaction of sensitive event keys by name."""

    def filter(self, record: logging.LogRecord) -> bool:
        for key, value in list(record.__dict__.items()):
            if key.startswith("_") or key in _STANDARD_RECORD_ATTRIBUTES:
                continue
            if _is_sensitive_key(key):
                record.__dict__[key] = REDACTED
            elif isinstance(value, Mapping | list | tuple):
                record.__dict__[key] = _redact_value(value)
        return True


def _format_timestamp(created: float) -> str:
    moment = datetime.fromtimestamp(created, tz=UTC)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _event_fields(record: logging.LogRecord) -> dict[str, object]:
    fields: dict[str, object] = {}
    for key, value in record.__dict__.items():
        if key == REQUEST_ID_FIELD or key.startswith("_") or key in _STANDARD_RECORD_ATTRIBUTES:
            continue
        fields[key] = value
    return fields


class JsonFormatter(logging.Formatter):
    """Render one JSON object per log record."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": _format_timestamp(record.created),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": get_request_id(),
        }
        # Core fields are authoritative; event fields cannot shadow them.
        for key, value in _event_fields(record).items():
            payload.setdefault(key, value)
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class ConsoleFormatter(logging.Formatter):
    """Render a single human-readable line per log record."""

    def format(self, record: logging.LogRecord) -> str:
        parts = [
            _format_timestamp(record.created),
            record.levelname,
            record.name,
            f"{REQUEST_ID_FIELD}={get_request_id() or '-'}",
            record.getMessage(),
        ]
        for key, value in _event_fields(record).items():
            rendered = value if isinstance(value, str) else json.dumps(value, default=str)
            parts.append(f"{key}={rendered}")
        line = " ".join(parts)
        if record.exc_info:
            line = f"{line}\n{self.formatException(record.exc_info)}"
        return line


def configure_logging(settings: Settings, *, stream: IO[str] | None = None) -> None:
    """Install the structured handler on the root logger; safe to call repeatedly."""
    root = logging.getLogger()
    for existing_handler in list(root.handlers):
        if existing_handler.get_name() == _HANDLER_NAME:
            root.removeHandler(existing_handler)

    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.set_name(_HANDLER_NAME)
    formatter: logging.Formatter
    if settings.log_format is LogFormat.JSON:
        formatter = JsonFormatter()
    else:
        formatter = ConsoleFormatter()
    handler.setFormatter(formatter)
    handler.addFilter(SensitiveDataFilter())

    root.addHandler(handler)
    root.setLevel(settings.log_level.value)

    # Access logs must not bypass the structured logger.
    access_logger = logging.getLogger("uvicorn.access")
    access_logger.disabled = True
    access_logger.propagate = False
