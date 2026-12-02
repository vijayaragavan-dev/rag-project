"""API-level authentication tests (contract matrix A1-A4).

The probe routes exist only inside this test module. They exercise the real
``create_app`` middleware stack, exception handlers, and the reusable auth
dependency without adding a test-only route to the production application.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from fastapi import FastAPI
from pydantic import BaseModel
from tests.fixtures.auth_keys import (
    TEST_AUDIENCE,
    TEST_ISSUER,
    auth_settings,
    generate_signing_key,
    make_token,
)

from app.auth.deps import AuthContextDep
from app.auth.jwks import JwksKeyStore
from app.auth.verifier import JwtVerifier


class _ProbeBody(BaseModel):
    """A client-supplied identity that must never become the authenticated one."""

    user_id: UUID | None = None


def _key_store(document: Mapping[str, Any] | None = None, *, failing: bool = False) -> JwksKeyStore:
    async def fetch() -> Mapping[str, Any]:
        if failing:
            raise httpx.ConnectTimeout("provider unavailable")
        assert document is not None
        return document

    return JwksKeyStore(
        fetch=fetch,
        cache_ttl_seconds=3600,
        min_refresh_interval_seconds=30,
    )


def _verifier(*, document: Mapping[str, Any] | None = None, failing: bool = False) -> JwtVerifier:
    return JwtVerifier(auth_settings(), key_store=_key_store(document, failing=failing))


def _app(verifier: JwtVerifier | None = None, *, omit_verifier: bool = False) -> FastAPI:
    app = create_app_for_test()
    if omit_verifier:
        del app.state.auth_verifier
    elif verifier is not None:
        app.state.auth_verifier = verifier

    @app.post("/api/v1/_auth-probe")
    async def probe(payload: _ProbeBody, context: AuthContextDep) -> dict[str, object]:
        return {
            "user_id": str(context.user_id),
            "role": context.role,
            "body_user_id": str(payload.user_id) if payload.user_id is not None else None,
        }

    return app


def create_app_for_test() -> FastAPI:
    from app.main import create_app

    return create_app(auth_settings())


@asynccontextmanager
async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    # ASGITransport does not run lifespan; the verifier is installed on app.state.
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


def _assert_error(
    response: httpx.Response,
    *,
    status: int,
    code: str,
    message: str,
) -> str:
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"] == {
        "code": code,
        "message": message,
        "details": None,
        "request_id": body["error"]["request_id"],
    }
    assert body["error"]["request_id"]
    assert response.headers["x-request-id"] == body["error"]["request_id"]
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    )
    return str(body["error"]["request_id"])


# A1: no Authorization header.
async def test_a1_missing_header_returns_401_unauthorized() -> None:
    async with _client(_app(_verifier(document=generate_signing_key().jwks_document))) as client:
        response = await client.post("/api/v1/_auth-probe", json={})

    _assert_error(response, status=401, code="unauthorized", message="Authentication is required.")
    assert response.headers["www-authenticate"] == "Bearer"


# A2: malformed schemes, duplicate headers, and a token in the query string.
@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer   "},
        {"Authorization": "Token abc.def.ghi"},
    ],
)
async def test_a2_malformed_header_returns_401(headers: dict[str, str]) -> None:
    async with _client(_app(_verifier(document=generate_signing_key().jwks_document))) as client:
        response = await client.post("/api/v1/_auth-probe", json={}, headers=headers)

    _assert_error(response, status=401, code="unauthorized", message="Authentication is required.")


async def test_a2_duplicate_authorization_headers_are_rejected() -> None:
    key = generate_signing_key()
    token = make_token(key)
    headers = [(b"authorization", f"Bearer {token}".encode()), (b"authorization", b"Bearer other")]

    async with _client(_app(_verifier(document=key.jwks_document))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={},
            headers=headers,
        )

    _assert_error(response, status=401, code="unauthorized", message="Authentication is required.")


async def test_a2_token_in_query_string_is_not_authentication() -> None:
    key = generate_signing_key()
    token = make_token(key)

    async with _client(_app(_verifier(document=key.jwks_document))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            params={"access_token": token, "user_id": str(uuid4())},
            json={},
        )

    _assert_error(response, status=401, code="unauthorized", message="Authentication is required.")


# A3: expired token.
async def test_a3_expired_token_returns_401_token_expired() -> None:
    key = generate_signing_key()
    token = make_token(key, exp_delta_seconds=-3600)

    async with _client(_app(_verifier(document=key.jwks_document))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )

    _assert_error(
        response,
        status=401,
        code="token_expired",
        message="The authentication token has expired.",
    )
    assert response.headers["www-authenticate"] == "Bearer"


# A4: wrong issuer, audience, role, invalid signature, and alg=none.
@pytest.mark.parametrize(
    "kwargs",
    [
        {"issuer": "https://other.supabase.co/auth/v1"},
        {"audience": "anon"},
        {"role": "anon"},
        {"role": "service_role"},
        {"claims_overrides": {"sub": "not-a-uuid"}},
    ],
)
async def test_a4_invalid_claims_return_401_invalid_token(kwargs: dict[str, Any]) -> None:
    key = generate_signing_key()
    token = make_token(key, **kwargs)

    async with _client(_app(_verifier(document=key.jwks_document))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )

    _assert_error(
        response,
        status=401,
        code="invalid_token",
        message="The authentication token is invalid.",
    )
    assert token not in response.text


async def test_a4_wrong_signature_returns_401_invalid_token() -> None:
    key = generate_signing_key()
    attacker = generate_signing_key(kid=key.kid)
    token = make_token(key, sign_with=attacker.private_key)

    async with _client(_app(_verifier(document=key.jwks_document))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )

    _assert_error(
        response,
        status=401,
        code="invalid_token",
        message="The authentication token is invalid.",
    )


async def test_a4_alg_none_is_rejected() -> None:
    key = generate_signing_key()
    token = jwt.encode(
        {
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "role": "authenticated",
            "sub": str(uuid4()),
            "exp": 9999999999,
        },
        key=None,
        algorithm="none",
    )

    async with _client(_app(_verifier(document=key.jwks_document))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )

    _assert_error(
        response,
        status=401,
        code="invalid_token",
        message="The authentication token is invalid.",
    )


async def test_a4_hs256_algorithm_is_rejected_in_jwks_mode() -> None:
    key = generate_signing_key()
    token = jwt.encode(
        {
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "role": "authenticated",
            "sub": str(uuid4()),
            "exp": 9999999999,
        },
        "x" * 40,
        algorithm="HS256",
        headers={"kid": key.kid},
    )

    async with _client(_app(_verifier(document=key.jwks_document))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )

    _assert_error(
        response,
        status=401,
        code="invalid_token",
        message="The authentication token is invalid.",
    )


# Success path and the no-override rule.
async def test_valid_token_identity_is_derived_only_from_the_token() -> None:
    key = generate_signing_key("ES256")
    user_id = uuid4()
    token = make_token(key, user_id=user_id)
    forged_body_user = uuid4()

    async with _client(_app(_verifier(document=key.jwks_document))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={"user_id": str(forged_body_user)},
            headers={"Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "user_id": str(user_id),
        "role": "authenticated",
        "body_user_id": str(forged_body_user),
    }


async def test_auth_unavailable_is_503_and_distinct_from_invalid_credentials() -> None:
    # A validly shaped token cannot be verified because no keys are reachable.
    key = generate_signing_key()
    token = make_token(key)

    async with _client(_app(_verifier(failing=True))) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={},
            headers={"Authorization": f"Bearer {token}"},
        )

    _assert_error(
        response,
        status=503,
        code="auth_unavailable",
        message="Authentication is temporarily unavailable.",
    )
    assert "www-authenticate" not in response.headers
    assert "ConnectTimeout" not in response.text
    assert token not in response.text


async def test_missing_verifier_fails_closed_with_503() -> None:
    async with _client(_app(omit_verifier=True)) as client:
        response = await client.post(
            "/api/v1/_auth-probe",
            json={},
            headers={"Authorization": "Bearer anything"},
        )

    _assert_error(
        response,
        status=503,
        code="auth_unavailable",
        message="Authentication is temporarily unavailable.",
    )
