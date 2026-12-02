"""End-to-end wiring of the database dependencies through FastAPI."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, cast

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.api.deps import get_connection
from app.core.config import Settings
from app.db.client import Database
from app.main import create_app

SENTINEL_CONNECTION = cast(AsyncConnection, object())
PASSWORD = "sup3r-secret-value"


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


def _configured_database() -> Database:
    return Database(engine=cast(AsyncEngine, _NoopEngine()), ready_timeout_seconds=2)


@pytest.fixture
def api_app() -> FastAPI:
    app = create_app(Settings(_env_file=None, app_env="test"))

    @app.get("/api/v1/_probe/database")
    async def probe(
        connection: Annotated[AsyncConnection, Depends(get_connection)],
    ) -> dict[str, bool]:
        return {"ok": True}

    return app


@pytest.fixture
async def api_client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def test_a_connection_failure_becomes_the_503_envelope(
    api_app: FastAPI,
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    exc = OperationalError(
        "SELECT 1",
        {},
        OSError(
            f"cannot connect to postgresql+asyncpg://db_user:{PASSWORD}@db.internal:5432/knowledge"
        ),
    )
    monkeypatch.setattr(Database, "transaction", lambda self: _FailingTransaction(exc))
    api_app.state.database = _configured_database()

    with caplog.at_level(logging.WARNING, logger="app.database"):
        response = await api_client.get("/api/v1/_probe/database")

    assert response.status_code == 503
    payload = response.json()
    assert payload["error"]["code"] == "database_unavailable"
    assert payload["error"]["message"] == "The service is temporarily unavailable."
    assert payload["error"]["request_id"] == response.headers["X-Request-ID"]
    assert PASSWORD not in response.text
    assert "db.internal" not in response.text
    assert "OperationalError" not in response.text
    assert response.headers["Cache-Control"] == "no-store"

    failure = next(
        record for record in caplog.records if record.getMessage() == "database_request_failed"
    )
    assert PASSWORD not in failure.error  # type: ignore[attr-defined]
    assert "db.internal" not in failure.error  # type: ignore[attr-defined]
    assert failure.exc_info is None


async def test_a_missing_client_fails_through_the_same_envelope(
    api_app: FastAPI, api_client: httpx.AsyncClient
) -> None:
    response = await api_client.get("/api/v1/_probe/database")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert "postgresql" not in response.text.lower()


async def test_the_dependency_commits_a_successful_request(
    api_app: FastAPI,
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    @asynccontextmanager
    async def recording_transaction(self: Database) -> AsyncIterator[AsyncConnection]:
        events.append("enter")
        try:
            yield SENTINEL_CONNECTION
        except BaseException:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    monkeypatch.setattr(Database, "transaction", recording_transaction)
    api_app.state.database = _configured_database()

    response = await api_client.get("/api/v1/_probe/database")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    # ASGITransport runs the application to completion, so this proves the commit
    # happened for a successful request. It does not prove the commit precedes the
    # response bytes; write routes use scope="function" for that ordering (M2).
    assert events == ["enter", "commit"]
