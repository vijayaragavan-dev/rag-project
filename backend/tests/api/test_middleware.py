from __future__ import annotations

import uuid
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


async def _ping() -> dict[str, bool]:
    return {"ok": True}


@pytest.mark.parametrize(
    "inbound_request_id",
    [
        "abcdefgh",
        "0f8fad5b-d9cb-469f-a165-70867728950e",
        "req.A-B_c-123",
        "x" * 64,
    ],
)
async def test_valid_inbound_request_id_is_echoed(inbound_request_id: str) -> None:
    async with _client(_app()) as client:
        response = await client.get("/health", headers={"X-Request-ID": inbound_request_id})

    assert response.headers["x-request-id"] == inbound_request_id


@pytest.mark.parametrize(
    "inbound_request_id",
    [
        "short",
        "x" * 65,
        "contains space",
        "contains/slash",
        "contains;semicolon",
    ],
)
async def test_invalid_inbound_request_id_is_replaced_with_uuid4(inbound_request_id: str) -> None:
    async with _client(_app()) as client:
        response = await client.get("/health", headers={"X-Request-ID": inbound_request_id})

    generated = response.headers["x-request-id"]
    assert generated != inbound_request_id
    assert uuid.UUID(generated).version == 4


async def test_request_id_is_echoed_on_an_error_response(client: httpx.AsyncClient) -> None:
    response = await client.get(
        "/missing-route",
        headers={"X-Request-ID": "error-case-1234"},
    )

    assert response.status_code == 404
    assert response.headers["x-request-id"] == "error-case-1234"
    assert response.json()["error"]["request_id"] == "error-case-1234"


async def test_configured_request_id_header_is_used() -> None:
    async with _client(_app(request_id_header="X-Correlation-ID")) as client:
        response = await client.get("/health", headers={"X-Correlation-ID": "correlation-1234"})

    assert response.headers["x-correlation-id"] == "correlation-1234"
    assert "x-request-id" not in response.headers


async def test_api_paths_are_not_cacheable() -> None:
    app = _app()
    app.add_api_route("/api/v1/ping", _ping, methods=["GET"])

    async with _client(app) as client:
        api_response = await client.get("/api/v1/ping")
        health_response = await client.get("/health")

    assert api_response.status_code == 200
    assert api_response.headers["cache-control"] == "no-store"
    assert api_response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in api_response.headers["content-security-policy"]
    assert "cache-control" not in health_response.headers


async def test_security_headers_can_be_disabled() -> None:
    async with _client(_app(security_headers_enabled=False)) as client:
        response = await client.get("/health")

    assert "x-content-type-options" not in response.headers
    assert "content-security-policy" not in response.headers
    # Request correlation is not a security header and stays enabled.
    assert response.headers["x-request-id"]


async def test_hsts_is_emitted_only_in_production_with_hsts_enabled() -> None:
    production_auth = {
        "supabase_url": "https://project.supabase.co",
        "supabase_jwt_issuer": "https://project.supabase.co/auth/v1",
    }
    async with _client(
        _app(
            app_env=AppEnv.PRODUCTION,
            hsts_enabled=True,
            hsts_max_age_seconds=1234,
            **production_auth,
        )
    ) as client:
        production_response = await client.get("/health")

    async with _client(
        _app(app_env=AppEnv.PRODUCTION, hsts_enabled=False, **production_auth)
    ) as client:
        disabled_response = await client.get("/health")

    async with _client(_app(app_env=AppEnv.DEVELOPMENT, hsts_enabled=True)) as client:
        development_response = await client.get("/health")

    assert production_response.headers["strict-transport-security"] == "max-age=1234"
    assert "strict-transport-security" not in disabled_response.headers
    assert "strict-transport-security" not in development_response.headers


async def test_allowed_cors_origin_is_reflected() -> None:
    async with _client(_app()) as client:
        response = await client.get(
            "/health",
            headers={"Origin": "http://localhost:5173"},
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    exposed_headers = response.headers["access-control-expose-headers"].lower()
    assert "x-request-id" in exposed_headers


async def test_disallowed_cors_origin_gets_no_allow_origin_header() -> None:
    async with _client(_app()) as client:
        response = await client.get(
            "/health",
            headers={"Origin": "https://untrusted.example"},
        )

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


async def test_cors_preflight_advertises_methods_and_headers() -> None:
    async with _client(_app()) as client:
        response = await client.options(
            "/api/v1/ping",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    allowed_methods = response.headers["access-control-allow-methods"]
    assert "GET" in allowed_methods
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers
    assert "x-request-id" in allowed_headers
