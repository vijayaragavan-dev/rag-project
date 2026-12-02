"""JWT verification against Supabase's asymmetric JWKS or the legacy HS256 secret."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import UUID

import jwt

from app.auth.context import AuthContext
from app.auth.errors import (
    AuthUnavailableError,
    InvalidTokenError,
    TokenExpiredError,
    UnauthorizedError,
)
from app.auth.jwks import JwksKeyStore, build_jwks_fetcher
from app.core.config import JwtVerificationMode, Settings

logger = logging.getLogger("app.auth")

MAX_TOKEN_LENGTH: Final = 8192
AUTHENTICATED_ROLE: Final = "authenticated"


def extract_bearer_token(header_values: list[str]) -> str:
    """Return the single Bearer token, or raise ``UnauthorizedError``.

    Duplicate ``Authorization`` headers are rejected rather than resolved, because
    different proxies may honor different values.
    """
    if len(header_values) != 1:
        raise UnauthorizedError("Exactly one Authorization header is required.")
    value = header_values[0].strip()
    scheme, separator, token = value.partition(" ")
    if not separator or scheme.lower() != "bearer":
        raise UnauthorizedError("The Authorization header must use the Bearer scheme.")
    token = token.strip()
    if not token:
        raise UnauthorizedError("The Bearer token is missing.")
    if len(token) > MAX_TOKEN_LENGTH:
        raise InvalidTokenError("The token is too long.")
    if any(character.isspace() for character in token):
        raise InvalidTokenError("The token is malformed.")
    return token


class JwtVerifier:
    """Verify a Supabase access token and return a minimal identity."""

    def __init__(self, settings: Settings, *, key_store: JwksKeyStore | None = None) -> None:
        self._settings = settings
        self._issuer = settings.jwt_issuer
        self._audience = settings.supabase_jwt_audience
        self._leeway = timedelta(seconds=settings.supabase_jwt_leeway_seconds)
        self._mode = settings.supabase_jwt_verification_mode
        self._algorithms = tuple(settings.supabase_jwt_algorithms)
        self._key_store = key_store
        if self._mode is JwtVerificationMode.JWKS and self._key_store is None:
            jwks_url = settings.jwks_url
            if jwks_url is not None:
                self._key_store = JwksKeyStore(
                    fetch=build_jwks_fetcher(
                        jwks_url,
                        timeout_seconds=settings.supabase_jwks_timeout_seconds,
                    ),
                    cache_ttl_seconds=settings.supabase_jwks_cache_ttl_seconds,
                    min_refresh_interval_seconds=(
                        settings.supabase_jwks_min_refresh_interval_seconds
                    ),
                )

    @property
    def configured(self) -> bool:
        """Return whether this verifier has everything it needs to verify a token."""
        if self._issuer is None:
            return False
        if self._mode is JwtVerificationMode.HS256:
            return self._settings.supabase_jwt_secret is not None
        return self._key_store is not None

    async def verify(self, token: str) -> AuthContext:
        if not self.configured:
            raise AuthUnavailableError("Authentication is not configured.")
        if self._issuer is None:
            raise AuthUnavailableError("The token issuer is not configured.")

        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("The token header is not valid.") from exc
        algorithm = header.get("alg")
        if not isinstance(algorithm, str) or algorithm not in self._algorithms:
            raise InvalidTokenError("The token algorithm is not allowed.")

        key: Any
        if self._mode is JwtVerificationMode.HS256:
            secret = self._settings.supabase_jwt_secret
            if secret is None:
                raise AuthUnavailableError("The token secret is not configured.")
            key = secret.get_secret_value()
        else:
            kid = header.get("kid")
            if not isinstance(kid, str) or not kid:
                raise InvalidTokenError("The token has no key identifier.")
            store = self._key_store
            if store is None:
                raise AuthUnavailableError("Signing keys are not available.")
            key = (await store.get_key(kid, algorithm=algorithm)).key

        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=[algorithm],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={
                    "require": ["exp", "sub", "iss", "aud", "role"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_nbf": True,
                    "verify_aud": True,
                    "verify_iss": True,
                    "verify_iat": False,
                },
            )
        except (jwt.ExpiredSignatureError, jwt.ImmatureSignatureError) as exc:
            raise TokenExpiredError("The token has expired.") from exc
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("The token is not valid.") from exc

        if claims.get("role") != AUTHENTICATED_ROLE:
            raise InvalidTokenError("The token role is not authenticated.")

        subject = claims.get("sub")
        if not isinstance(subject, str):
            raise InvalidTokenError("The token subject is not valid.")
        try:
            user_id = UUID(subject)
        except (ValueError, AttributeError) as exc:
            raise InvalidTokenError("The token subject is not a UUID.") from exc

        expires_at = claims.get("exp")
        if not isinstance(expires_at, int | float) or isinstance(expires_at, bool):
            raise InvalidTokenError("The token expiry is not valid.")

        jti = claims.get("jti")
        return AuthContext(
            user_id=user_id,
            role=AUTHENTICATED_ROLE,
            exp=datetime.fromtimestamp(float(expires_at), tz=UTC),
            jti=jti if isinstance(jti, str) and jti else None,
        )

    async def prefetch(self) -> None:
        """Warm the key cache at startup; a failure is a warning, not a crash."""
        if self._mode is not JwtVerificationMode.JWKS or self._key_store is None:
            return
        try:
            await self._key_store.refresh()
        except AuthUnavailableError as exc:
            logger.warning(
                "jwks_prefetch_failed",
                extra={"event": "jwks_prefetch_failed", "error_type": type(exc).__name__},
            )
