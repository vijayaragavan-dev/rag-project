from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import cast

import pytest
from fastapi import FastAPI
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from starlette.requests import Request

from app.api.deps import DATABASE_UNAVAILABLE_MESSAGE, get_connection, get_database
from app.core.config import Settings
from app.core.errors import AppError
from app.db.client import Database
from app.main import create_app

SENTINEL_CONNECTION = cast(AsyncConnection, object())


class _NoopEngine:
    async def dispose(self) -> None:
        return None


class _FailingTransaction:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def __aenter__(self) -> AsyncConnection:
        raise self._exc

    async def __aexit__(self, *args: object) -> bool:
        return False


def _app() -> FastAPI:
    return create_app(Settings(_env_file=None, app_env="test"))


def _request(app: FastAPI) -> Request:
    return Request({"type": "http", "app": app, "method": "GET", "path": "/", "headers": []})


def _configured_database() -> Database:
    return Database(engine=cast(AsyncEngine, _NoopEngine()), ready_timeout_seconds=2)


def _recording_transaction(events: list[str]):
    @asynccontextmanager
    async def transaction(self: Database) -> AsyncIterator[AsyncConnection]:
        events.append("enter")
        try:
            yield SENTINEL_CONNECTION
        except BaseException:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    return transaction


def test_get_database_returns_the_process_client() -> None:
    app = _app()
    database = _configured_database()
    app.state.database = database

    assert get_database(_request(app)) is database


def test_get_database_rejects_a_missing_client() -> None:
    with pytest.raises(AppError) as excinfo:
        get_database(_request(_app()))

    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "database_unavailable"
    assert excinfo.value.message == DATABASE_UNAVAILABLE_MESSAGE
    assert excinfo.value.details is None


def test_get_database_rejects_an_unconfigured_client() -> None:
    app = _app()
    app.state.database = Database(engine=None, ready_timeout_seconds=2)

    with pytest.raises(AppError) as excinfo:
        get_database(_request(app))

    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "database_unavailable"


async def test_get_database_rejects_a_disposed_client() -> None:
    app = _app()
    database = _configured_database()
    await database.dispose()
    app.state.database = database

    with pytest.raises(AppError) as excinfo:
        get_database(_request(app))

    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "database_unavailable"


async def test_get_connection_commits_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    monkeypatch.setattr(Database, "transaction", _recording_transaction(events))

    dependency = get_connection(_configured_database())
    connection = await anext(dependency)

    assert connection is SENTINEL_CONNECTION
    with pytest.raises(StopAsyncIteration):
        await anext(dependency)
    assert events == ["enter", "commit"]


async def test_get_connection_rolls_back_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    monkeypatch.setattr(Database, "transaction", _recording_transaction(events))

    dependency = get_connection(_configured_database())
    await anext(dependency)

    with pytest.raises(RuntimeError, match="boom"):
        await dependency.athrow(RuntimeError("boom"))

    assert events == ["enter", "rollback"]


async def test_get_connection_maps_database_failures_to_503(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    exc = OperationalError(
        "SELECT 1",
        {},
        OSError(
            "cannot connect to postgresql+asyncpg://db_user:sup3r-secret-value@"
            "db.internal:5432/knowledge: password authentication failed"
        ),
    )
    monkeypatch.setattr(Database, "transaction", lambda self: _FailingTransaction(exc))

    dependency = get_connection(_configured_database())
    with caplog.at_level(logging.WARNING, logger="app.database"):
        with pytest.raises(AppError) as excinfo:
            await anext(dependency)

    assert excinfo.value.status_code == 503
    assert excinfo.value.code == "database_unavailable"
    assert excinfo.value.message == DATABASE_UNAVAILABLE_MESSAGE
    # The driver message must not be chained into a later traceback.
    assert excinfo.value.__cause__ is None

    failure = next(
        record for record in caplog.records if record.getMessage() == "database_request_failed"
    )
    assert failure.error_type == "OperationalError"  # type: ignore[attr-defined]
    assert "sup3r-secret-value" not in failure.error  # type: ignore[attr-defined]
    assert "db.internal" not in failure.error  # type: ignore[attr-defined]
    assert "[REDACTED]" in failure.error  # type: ignore[attr-defined]
    assert failure.exc_info is None
