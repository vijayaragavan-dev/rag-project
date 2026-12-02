from __future__ import annotations

import json
import logging
from datetime import datetime
from io import StringIO

import pytest

from app.core.config import LogFormat, LogLevel, Settings
from app.core.logging import (
    REDACTED,
    configure_logging,
    get_request_id,
    reset_request_id,
    set_request_id,
)


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)


def _log_json(log_stream: StringIO) -> dict[str, object]:
    lines = log_stream.getvalue().strip().splitlines()
    assert lines, "expected at least one log line"
    payload = json.loads(lines[-1])
    assert isinstance(payload, dict)
    return payload


def test_json_record_contains_required_fields_and_request_id() -> None:
    log_stream = StringIO()
    configure_logging(_settings(), stream=log_stream)
    token = set_request_id("0f8fad5b-d9cb-469f-a165-70867728950e")
    try:
        logging.getLogger("tests.logging").info(
            "health_checked",
            extra={"event": "health_checked", "duration_ms": 3},
        )
    finally:
        reset_request_id(token)

    record = _log_json(log_stream)

    assert {"timestamp", "level", "logger", "message", "request_id"} <= record.keys()
    assert record["level"] == "INFO"
    assert record["logger"] == "tests.logging"
    assert record["message"] == "health_checked"
    assert record["request_id"] == "0f8fad5b-d9cb-469f-a165-70867728950e"
    assert record["event"] == "health_checked"
    assert record["duration_ms"] == 3
    parsed = datetime.fromisoformat(str(record["timestamp"]).replace("Z", "+00:00"))
    assert parsed.tzinfo is not None


def test_request_id_is_null_outside_a_request() -> None:
    log_stream = StringIO()
    configure_logging(_settings(), stream=log_stream)

    logging.getLogger("tests.logging").info("outside_request")

    record = _log_json(log_stream)
    assert "request_id" in record
    assert record["request_id"] is None
    assert get_request_id() is None


def test_sensitive_keys_are_redacted_at_any_depth() -> None:
    log_stream = StringIO()
    configure_logging(_settings(), stream=log_stream)

    logging.getLogger("tests.logging").info(
        "auth_debug",
        extra={
            "authorization": "Bearer super-secret-jwt",
            "password": "hunter2",
            "nested": {
                "api_key": "key-material",
                "database_url": "postgresql://db.invalid/app",
            },
            "token_count": 42,
        },
    )

    raw_output = log_stream.getvalue()
    record = _log_json(log_stream)

    assert record["authorization"] == REDACTED
    assert record["password"] == REDACTED
    assert record["nested"] == {"api_key": REDACTED, "database_url": REDACTED}
    # A token *count* is an approved diagnostic field and must not be redacted.
    assert record["token_count"] == 42
    assert "super-secret-jwt" not in raw_output
    assert "hunter2" not in raw_output
    assert "key-material" not in raw_output


def test_console_format_is_not_json() -> None:
    log_stream = StringIO()
    configure_logging(_settings(log_format=LogFormat.CONSOLE), stream=log_stream)

    logging.getLogger("tests.logging").info("console_message", extra={"event": "console_event"})

    line = log_stream.getvalue().strip()
    assert "console_message" in line
    assert "event=console_event" in line
    with pytest.raises(json.JSONDecodeError):
        json.loads(line)


def test_configure_logging_is_idempotent() -> None:
    log_stream = StringIO()
    settings = _settings()

    configure_logging(settings, stream=log_stream)
    configure_logging(settings, stream=log_stream)
    logging.getLogger("tests.logging").info("only_once")

    output = log_stream.getvalue()
    assert output.count('"message": "only_once"') == 1


def test_configure_logging_sets_the_root_level() -> None:
    root = logging.getLogger()
    original_level = root.level
    log_stream = StringIO()
    try:
        configure_logging(_settings(log_level=LogLevel.DEBUG), stream=log_stream)
        assert root.level == logging.DEBUG
    finally:
        root.setLevel(original_level)


def test_configure_logging_disables_uvicorn_access_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    access_logger = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(access_logger, "disabled", False)

    configure_logging(_settings(), stream=StringIO())

    assert access_logger.disabled is True
