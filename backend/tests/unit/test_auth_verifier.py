from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import jwt
import pytest
from tests.fixtures.auth_keys import auth_settings as _settings
from tests.fixtures.auth_keys import generate_signing_key, make_token

from app.auth.errors import (
    AuthUnavailableError,
    InvalidTokenError,
    TokenExpiredError,
    UnauthorizedError,
)
from app.auth.jwks import JwksKeyStore
from app.auth.verifier import JwtVerifier, extract_bearer_token
from app.core.config import Settings


def _store_for(document: Mapping[str, Any], *, calls: list[int] | None = None) -> JwksKeyStore:
    async def fetch() -> Mapping[str, Any]:
        if calls is not None:
            calls.append(1)
        return document

    return JwksKeyStore(
        fetch=fetch,
        cache_ttl_seconds=3600,
        min_refresh_interval_seconds=30,
    )


class TestExtractBearerToken:
    def test_accepts_one_bearer_header_case_insensitively(self) -> None:
        assert extract_bearer_token(["Bearer abc.def.ghi"]) == "abc.def.ghi"
        assert extract_bearer_token(["bearer abc"]) == "abc"

    @pytest.mark.parametrize("headers", [[], ["Bearer a", "Bearer b"]])
    def test_missing_or_duplicate_headers_are_rejected(self, headers: list[str]) -> None:
        with pytest.raises(UnauthorizedError):
            extract_bearer_token(headers)

    @pytest.mark.parametrize("value", ["Basic abc", "Bearer", "Bearer   ", "abc.def.ghi"])
    def test_wrong_scheme_or_missing_token_is_rejected(self, value: str) -> None:
        with pytest.raises(UnauthorizedError):
            extract_bearer_token([value])

    def test_token_with_internal_whitespace_is_malformed(self) -> None:
        with pytest.raises(InvalidTokenError):
            extract_bearer_token(["Bearer abc def"])

    def test_oversized_token_is_rejected(self) -> None:
        with pytest.raises(InvalidTokenError):
            extract_bearer_token(["Bearer " + "a" * 9000])


class TestJwtVerifier:
    async def test_valid_rs256_token_builds_the_identity(self) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        context = await verifier.verify(make_token(key))

        assert context.role == "authenticated"
        assert context.jti is not None

    async def test_valid_es256_token_builds_the_identity(self) -> None:
        key = generate_signing_key("ES256", kid="ec-key")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        context = await verifier.verify(make_token(key))

        assert context.role == "authenticated"

    async def test_signature_from_another_key_is_rejected(self) -> None:
        key = generate_signing_key("RS256")
        attacker = generate_signing_key("RS256", kid=key.kid)
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        with pytest.raises(InvalidTokenError):
            await verifier.verify(make_token(key, sign_with=attacker.private_key))

    async def test_unsigned_token_is_rejected(self) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))
        unsigned = jwt.encode(
            {
                "iss": "https://project.supabase.co/auth/v1",
                "aud": "authenticated",
                "role": "authenticated",
                "sub": "3c5d7e9f-1a2b-4c3d-8e4f-5a6b7c8d9e0f",
                "exp": 9999999999,
            },
            key=None,
            algorithm="none",
        )

        with pytest.raises(InvalidTokenError):
            await verifier.verify(unsigned)

    async def test_hs256_algorithm_is_not_accepted_in_jwks_mode(self) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))
        forged = jwt.encode(
            {
                "iss": "https://project.supabase.co/auth/v1",
                "aud": "authenticated",
                "role": "authenticated",
                "sub": "3c5d7e9f-1a2b-4c3d-8e4f-5a6b7c8d9e0f",
                "exp": 9999999999,
            },
            "x" * 40,
            algorithm="HS256",
            headers={"kid": key.kid},
        )

        with pytest.raises(InvalidTokenError):
            await verifier.verify(forged)

    async def test_expired_token_is_token_expired(self) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        with pytest.raises(TokenExpiredError):
            await verifier.verify(make_token(key, exp_delta_seconds=-3600))

    async def test_not_yet_valid_token_is_token_expired(self) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        with pytest.raises(TokenExpiredError):
            await verifier.verify(make_token(key, nbf_delta_seconds=3600))

    async def test_expiry_inside_leeway_is_accepted(self) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        context = await verifier.verify(make_token(key, exp_delta_seconds=-30))

        assert context.user_id is not None

    @pytest.mark.parametrize(
        "overrides",
        [
            {"issuer": "https://other.supabase.co/auth/v1"},
            {"audience": "anon"},
            {"role": "anon"},
            {"role": "service_role"},
            {"user_id": None, "claims_overrides": {"sub": "not-a-uuid"}},
        ],
    )
    async def test_invalid_claims_are_rejected(self, overrides: dict[str, Any]) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        with pytest.raises(InvalidTokenError):
            await verifier.verify(make_token(key, **overrides))

    @pytest.mark.parametrize("claim", ["exp", "iss", "aud", "sub", "role"])
    async def test_required_claims_are_required(self, claim: str) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        with pytest.raises(InvalidTokenError):
            await verifier.verify(make_token(key, drop=(claim,)))

    async def test_missing_kid_is_rejected(self) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))
        token = make_token(key, kid="")

        with pytest.raises(InvalidTokenError):
            await verifier.verify(token)

    async def test_unconfigured_verifier_fails_closed(self) -> None:
        verifier = JwtVerifier(_settings(supabase_url=None, supabase_jwt_issuer=""))

        with pytest.raises(AuthUnavailableError):
            await verifier.verify("a.b.c")

    async def test_malformed_token_is_rejected(self) -> None:
        key = generate_signing_key("RS256")
        verifier = JwtVerifier(_settings(), key_store=_store_for(key.jwks_document))

        with pytest.raises(InvalidTokenError):
            await verifier.verify("not-a-jwt")


class TestLegacyHs256:
    """The legacy shared-secret path is opt-in and never used in JWKS mode."""

    @staticmethod
    def _settings() -> Settings:
        return _settings(
            supabase_jwt_verification_mode="hs256",
            supabase_jwt_algorithms="HS256",
            supabase_jwt_secret="x" * 32,
        )

    async def test_valid_legacy_token_is_accepted(self) -> None:
        verifier = JwtVerifier(self._settings())
        key = generate_signing_key("RS256")

        context = await verifier.verify(make_token(key, algorithm="HS256", sign_with="x" * 32))

        assert context.role == "authenticated"

    async def test_wrong_shared_secret_is_rejected(self) -> None:
        verifier = JwtVerifier(self._settings())
        key = generate_signing_key("RS256")
        token = make_token(key, algorithm="HS256", sign_with="y" * 32)

        with pytest.raises(InvalidTokenError):
            await verifier.verify(token)

    async def test_asymmetric_algorithm_is_rejected_in_hs256_mode(self) -> None:
        verifier = JwtVerifier(self._settings())
        key = generate_signing_key("RS256")

        with pytest.raises(InvalidTokenError):
            await verifier.verify(make_token(key))
