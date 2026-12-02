"""Generated local signing keys and token builders for authentication tests.

No real Supabase key, token, or secret is used anywhere. Keys are generated in
the test process and never leave it.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from app.core.config import Settings

TEST_SUPABASE_URL = "https://project.supabase.co"
TEST_ISSUER = f"{TEST_SUPABASE_URL}/auth/v1"
TEST_AUDIENCE = "authenticated"


@dataclass(frozen=True, slots=True)
class SigningKey:
    private_key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey
    public_jwk: dict[str, Any]
    algorithm: str
    kid: str

    @property
    def jwks_document(self) -> dict[str, Any]:
        return {"keys": [self.public_jwk]}


def generate_signing_key(algorithm: str = "RS256", *, kid: str = "test-key-1") -> SigningKey:
    """Generate an RSA or EC key and its public JWK for a test JWKS document."""
    if algorithm == "RS256":
        private_key: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        jwk = RSAAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    elif algorithm == "ES256":
        private_key = ec.generate_private_key(ec.SECP256R1())
        jwk = ECAlgorithm.to_jwk(private_key.public_key(), as_dict=True)
    else:
        raise ValueError(f"Unsupported test algorithm: {algorithm}")

    public_jwk = dict(jwk)
    public_jwk["kid"] = kid
    public_jwk["alg"] = algorithm
    public_jwk["use"] = "sig"
    return SigningKey(
        private_key=private_key,
        public_jwk=public_jwk,
        algorithm=algorithm,
        kid=kid,
    )


def auth_settings(**overrides: object) -> Settings:
    """Return settings sufficient for JWKS verification, with no real secret."""
    values: dict[str, object] = {
        "app_env": "test",
        "supabase_url": TEST_SUPABASE_URL,
        "supabase_jwt_issuer": TEST_ISSUER,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def make_token(
    signing_key: SigningKey,
    *,
    user_id: UUID | None = None,
    algorithm: str | None = None,
    kid: str | None = None,
    claims_overrides: dict[str, Any] | None = None,
    drop: tuple[str, ...] = (),
    exp_delta_seconds: int = 300,
    nbf_delta_seconds: int | None = None,
    issuer: str = TEST_ISSUER,
    audience: str = TEST_AUDIENCE,
    role: str = "authenticated",
    sign_with: Any | None = None,
) -> str:
    """Build a signed access token with Supabase-shaped claims."""
    now = datetime.now(tz=UTC)
    claims: dict[str, Any] = {
        "iss": issuer,
        "aud": audience,
        "role": role,
        "sub": str(user_id or uuid.uuid4()),
        "exp": int((now + timedelta(seconds=exp_delta_seconds)).timestamp()),
        "iat": int(now.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    if nbf_delta_seconds is not None:
        claims["nbf"] = int((now + timedelta(seconds=nbf_delta_seconds)).timestamp())
    if claims_overrides:
        claims.update(claims_overrides)
    for claim in drop:
        claims.pop(claim, None)
    headers = {"kid": kid if kid is not None else signing_key.kid}
    return jwt.encode(
        claims,
        sign_with if sign_with is not None else signing_key.private_key,
        algorithm=algorithm or signing_key.algorithm,
        headers=headers,
    )


class FakeClock:
    """A monotonic clock the test can advance explicitly."""

    def __init__(self, start: float | None = None) -> None:
        self._now = time.monotonic() if start is None else start

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds
