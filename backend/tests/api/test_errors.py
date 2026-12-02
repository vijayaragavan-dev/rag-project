from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from io import StringIO

import httpx
from fastapi import FastAPI
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import AppEnv, Settings
from app.core.errors import AppError, register_exception_handlers
from app.core.logging import configure_logging
from app.main import create_app


@asynccontextmanager
async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http_client:
        yield http_client


def _app(**overrides: object) -> FastAPI:
    return create_app(Settings(_env_file=None, app_env=AppEnv.TEST, **overrides))


async def test_unknown_route_returns_the_not_found_envelope(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/unknown")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "The requested resource was not found.",
            "details": None,
            "request_id": response.headers["x-request-id"],
        }
    }
    # Hardening applies to errors too, including API-path no-store and JSON CSP.
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]


async def test_wrong_method_returns_the_method_not_allowed_envelope(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/health")

    assert response.status_code == 405
    error = response.json()["error"]
    assert error["code"] == "method_not_allowed"
    assert error["message"] == "The HTTP method is not allowed."
    assert error["details"] is None
    assert error["request_id"] == response.headers["x-request-id"]
    # Routing still advertises the supported verbs.
    assert "GET" in response.headers["allow"]


async def test_validation_error_has_safe_details_without_the_rejected_input() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/echo")
    async def echo(limit: int) -> dict[str, int]:
        return {"limit": limit}

    async with _client(app) as client:
        response = await client.get("/echo", params={"limit": "not-a-number-zz"})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["message"] == "The request is invalid."
    assert body["error"]["request_id"] == response.headers["x-request-id"]

    details = body["error"]["details"]
    assert isinstance(details, dict)
    assert set(details) == {"fields"}
    fields = details["fields"]
    assert isinstance(fields, list)
    assert fields
    assert all(set(entry) == {"field", "type", "message"} for entry in fields)
    assert any(entry["field"].endswith("limit") for entry in fields)
    assert "not-a-number-zz" not in response.text
    assert "input" not in response.text
    assert body["error"]["request_id"] == response.headers["x-request-id"]


async def test_unhandled_exception_returns_generic_internal_error(
    app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    async def boom() -> None:
        raise RuntimeError("internal-detail-must-not-leak")

    app.add_api_route("/boom", boom, methods=["GET"])

    response = await client.get("/boom", headers={"X-Request-ID": "boom-case-1234"})

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["error"]["message"] == "An unexpected error occurred."
    assert body["error"]["details"] is None
    assert body["error"]["request_id"] == "boom-case-1234"
    assert response.headers["x-request-id"] == "boom-case-1234"
    assert "Traceback" not in response.text
    assert "internal-detail-must-not-leak" not in response.text
    # The synthesized 500 bypasses the inner header middleware and must still be hardened.
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" in response.headers


async def test_unhandled_exception_is_logged_with_request_id_and_stack(
    app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    log_stream = StringIO()
    configure_logging(Settings(_env_file=None, app_env=AppEnv.TEST), stream=log_stream)

    async def boom() -> None:
        raise RuntimeError("boom-for-log")

    app.add_api_route("/boom-log", boom, methods=["GET"])

    response = await client.get("/boom-log", headers={"X-Request-ID": "log-case-12345"})

    assert response.status_code == 500
    records = [
        json.loads(line) for line in log_stream.getvalue().strip().splitlines() if line.strip()
    ]
    failure = next(record for record in records if record.get("event") == "unhandled_exception")
    assert failure["request_id"] == "log-case-12345"
    assert "RuntimeError: boom-for-log" in failure["exc_info"]


async def test_app_error_maps_its_own_code_and_details(
    app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    async def not_found_document() -> None:
        raise AppError(
            "document_not_found",
            "The requested document does not exist.",
            status_code=404,
            details={"documentId": "6f1c2a7e-3b4d-4f8a-9c1e-2d5b7a9f0e11"},
        )

    app.add_api_route("/documents/missing", not_found_document, methods=["GET"])

    response = await client.get("/documents/missing")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "document_not_found"
    assert body["error"]["details"] == {"documentId": "6f1c2a7e-3b4d-4f8a-9c1e-2d5b7a9f0e11"}
    assert body["error"]["request_id"] == response.headers["x-request-id"]


async def test_http_401_uses_the_catalog_code_and_bearer_challenge(
    app: FastAPI,
    client: httpx.AsyncClient,
) -> None:
    async def unauthorized() -> None:
        raise StarletteHTTPException(status_code=401)

    app.add_api_route("/protected", unauthorized, methods=["GET"])

    response = await client.get("/protected")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.json()["error"]["message"] == "Authentication is required."
    assert response.headers["www-authenticate"] == "Bearer"


async def test_error_envelope_has_exactly_four_fields(client: httpx.AsyncClient) -> None:
    response = await client.get("/missing-route")

    error = response.json()["error"]
    assert set(error) == {"code", "message", "details", "request_id"}
