from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import pytest
from fastapi import FastAPI

from app.core.config import AppEnv, Settings
from app.main import create_app


@asynccontextmanager
async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


def _app(**overrides: object) -> FastAPI:
    values: dict[str, object] = {"app_env": AppEnv.TEST, **overrides}
    return create_app(Settings(_env_file=None, **values))


async def test_health_returns_exact_liveness_body(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"status": "ok"}
    assert set(response.json()) == {"status"}


async def test_health_carries_request_id_and_security_headers(client: httpx.AsyncClient) -> None:
    response = await client.get("/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in response.headers["content-security-policy"]
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert response.headers["x-request-id"]
    # /health is outside the API prefix, so it must stay cacheable.
    assert "cache-control" not in response.headers


async def test_health_works_in_production() -> None:
    async with _client(
        _app(
            app_env=AppEnv.PRODUCTION,
            supabase_url="https://project.supabase.co",
            supabase_jwt_issuer="https://project.supabase.co/auth/v1",
        )
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_openapi_is_available_when_docs_are_enabled(client: httpx.AsyncClient) -> None:
    openapi_response = await client.get("/openapi.json")
    docs_response = await client.get("/docs")

    assert openapi_response.status_code == 200
    assert docs_response.status_code == 200
    assert "/health" in openapi_response.json()["paths"]


@pytest.mark.parametrize("docs_path", ["/docs", "/redoc"])
async def test_docs_html_is_served_without_the_api_csp(
    docs_path: str, client: httpx.AsyncClient
) -> None:
    response = await client.get(docs_path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    # The strict API CSP would block the CDN assets and inline bootstrap of the docs UI.
    assert "default-src 'none'" not in response.headers.get("content-security-policy", "")
    assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
async def test_docs_are_all_hidden_when_disabled(path: str) -> None:
    async with _client(_app(enable_api_docs=False)) as client:
        response = await client.get(path)

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "The requested resource was not found."
    assert error["request_id"] == response.headers["x-request-id"]
