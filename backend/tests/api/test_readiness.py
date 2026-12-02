from __future__ import annotations

from collections.abc import AsyncIterator
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db.client import Database
from app.main import create_app


class _NoopEngine:
    async def dispose(self) -> None:
        return None


def _configured_database() -> Database:
    return Database(engine=cast(AsyncEngine, _NoopEngine()), ready_timeout_seconds=2)


@pytest.fixture
def api_app() -> FastAPI:
    return create_app(Settings(_env_file=None, app_env="test"))


@pytest.fixture
async def api_client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def test_readiness_reports_not_configured(
    api_app: FastAPI, api_client: httpx.AsyncClient
) -> None:
    api_app.state.database = Database(engine=None, ready_timeout_seconds=2)

    response = await api_client.get("/ready")

    assert response.status_code == 503
    payload = response.json()
    assert payload["error"]["code"] == "not_ready"
    assert payload["error"]["message"] == "The service is not ready."
    assert payload["error"]["details"] == {"checks": {"database": "not_configured"}}
    assert payload["error"]["request_id"] == response.headers["X-Request-ID"]
    assert response.headers["Cache-Control"] == "no-store"
    assert "postgresql" not in response.text.lower()
    assert "asyncpg" not in response.text.lower()
    assert "traceback" not in response.text.lower()


async def test_readiness_without_a_started_lifespan_is_not_configured(
    api_client: httpx.AsyncClient,
) -> None:
    response = await api_client.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["details"]["checks"]["database"] == "not_configured"


async def test_readiness_reports_an_unreachable_database(
    api_app: FastAPI, api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = _configured_database()

    async def unreachable() -> bool:
        return False

    monkeypatch.setattr(database, "ping", unreachable)
    api_app.state.database = database

    response = await api_client.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["details"] == {"checks": {"database": "unavailable"}}
    assert response.headers["Cache-Control"] == "no-store"


async def test_readiness_reports_unavailable_when_the_probe_raises(
    api_app: FastAPI, api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = _configured_database()

    async def explode() -> bool:
        raise RuntimeError("probe failed in an unexpected way")

    monkeypatch.setattr(database, "ping", explode)
    api_app.state.database = database

    response = await api_client.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "not_ready"
    assert response.json()["error"]["details"] == {"checks": {"database": "unavailable"}}
    assert "probe failed" not in response.text


async def test_readiness_treats_an_unexpected_client_as_not_configured(
    api_app: FastAPI, api_client: httpx.AsyncClient
) -> None:
    api_app.state.database = object()

    response = await api_client.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["details"] == {"checks": {"database": "not_configured"}}


async def test_readiness_reports_not_configured_after_disposal(
    api_app: FastAPI, api_client: httpx.AsyncClient
) -> None:
    database = _configured_database()
    await database.dispose()
    api_app.state.database = database

    response = await api_client.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["details"] == {"checks": {"database": "not_configured"}}


async def test_readiness_reports_ready(
    api_app: FastAPI, api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = _configured_database()

    async def reachable() -> bool:
        return True

    monkeypatch.setattr(database, "ping", reachable)
    api_app.state.database = database

    response = await api_client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok"}}
    assert response.headers["Cache-Control"] == "no-store"


async def test_health_does_not_touch_the_database(
    api_app: FastAPI, api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = _configured_database()

    async def explode() -> bool:
        raise AssertionError("/health must not probe the database")

    monkeypatch.setattr(database, "ping", explode)
    api_app.state.database = database

    response = await api_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_openapi_documents_the_readiness_failure(api_client: httpx.AsyncClient) -> None:
    response = await api_client.get("/openapi.json")

    assert response.status_code == 200
    assert "503" in response.json()["paths"]["/ready"]["get"]["responses"]
