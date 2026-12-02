"""Bounded JWKS retrieval and caching for Supabase asymmetric signing keys.

The cache is keyed by ``kid``. The URL comes only from validated settings, so a
token cannot steer the outbound request. Refreshes are single-flight; a failed
refresh serves warm keys (stale-while-error) and fails closed when the cache is
empty.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final

import httpx
import jwt

from app.auth.errors import AuthUnavailableError, InvalidTokenError

KeyFetcher = Callable[[], Awaitable[Mapping[str, Any]]]

_RSA_ALGORITHM: Final = "RS256"
_EC_ALGORITHM: Final = "ES256"
_ALGORITHM_KEY_TYPES: Final[dict[str, str]] = {
    "RS256": "RSA",
    "ES256": "EC",
}


def _reject_symmetric_or_malformed_keys(document: Mapping[str, Any]) -> dict[str, jwt.PyJWK]:
    """Return ``kid -> PyJWK`` for asymmetric signing keys only.

    A JWKS that contains a symmetric (``oct``) key is rejected outright: accepting
    it would permit an algorithm-confusion attack where a public JWKS value is
    used as an HMAC secret.
    """
    keys = document.get("keys")
    if not isinstance(keys, list) or not keys:
        raise AuthUnavailableError("The JWKS document contains no keys.")

    parsed: dict[str, jwt.PyJWK] = {}
    for entry in keys:
        if not isinstance(entry, dict):
            raise AuthUnavailableError("The JWKS document contains a malformed key.")
        key_type = entry.get("kty")
        if key_type == "oct":
            raise AuthUnavailableError("The JWKS document contains a symmetric key.")
        if key_type not in ("RSA", "EC"):
            # Unknown asymmetric types are ignored rather than trusted.
            continue
        use = entry.get("use")
        if use is not None and use != "sig":
            continue
        kid = entry.get("kid")
        if not isinstance(kid, str) or not kid or len(kid) > 256:
            raise AuthUnavailableError("The JWKS document contains a key without a usable kid.")
        try:
            parsed[kid] = jwt.PyJWK(entry)
        except jwt.PyJWTError as exc:
            raise AuthUnavailableError("The JWKS document contains an unusable key.") from exc
    if not parsed:
        raise AuthUnavailableError("The JWKS document contains no usable signing keys.")
    return parsed


class JwksKeyStore:
    """A TTL cache with a minimum interval between refresh attempts."""

    def __init__(
        self,
        *,
        fetch: KeyFetcher,
        cache_ttl_seconds: int,
        min_refresh_interval_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetch = fetch
        self._cache_ttl_seconds = cache_ttl_seconds
        self._min_refresh_interval_seconds = min_refresh_interval_seconds
        self._clock = clock
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at: float | None = None
        self._last_refresh_attempt: float | None = None
        self._lock = asyncio.Lock()

    @property
    def has_keys(self) -> bool:
        return bool(self._keys)

    def _is_fresh(self, now: float) -> bool:
        if self._fetched_at is None:
            return False
        return (now - self._fetched_at) < self._cache_ttl_seconds

    def _refresh_allowed(self, now: float) -> bool:
        if self._last_refresh_attempt is None:
            return True
        return (now - self._last_refresh_attempt) >= self._min_refresh_interval_seconds

    def _select(self, kid: str, algorithm: str) -> jwt.PyJWK:
        jwk = self._keys.get(kid)
        if jwk is None:
            raise InvalidTokenError("The token references an unknown signing key.")
        expected_type = _ALGORITHM_KEY_TYPES.get(algorithm)
        if expected_type is None or jwk.key_type != expected_type:
            raise InvalidTokenError("The signing key type does not match the token algorithm.")
        if jwk.public_key_use not in (None, "sig"):
            raise InvalidTokenError("The signing key is not a signature key.")
        return jwk

    async def _refresh(self) -> None:
        """Fetch and replace the key set; raises ``AuthUnavailableError`` on failure."""
        self._last_refresh_attempt = self._clock()
        try:
            document = await self._fetch()
            parsed = _reject_symmetric_or_malformed_keys(document)
        except AuthUnavailableError:
            raise
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise AuthUnavailableError("Signing keys could not be retrieved.") from exc
        self._keys = parsed
        self._fetched_at = self._clock()

    async def refresh(self) -> None:
        """Refresh the cache now; used by startup prefetch and tests."""
        async with self._lock:
            await self._refresh()

    async def get_key(self, kid: str, *, algorithm: str) -> jwt.PyJWK:
        """Return the key for ``kid``, refreshing at most once when necessary."""
        now = self._clock()
        if self._is_fresh(now):
            try:
                return self._select(kid, algorithm)
            except InvalidTokenError:
                if not self._refresh_allowed(now):
                    raise
                # Unknown kid in a fresh set may be a rotation: fall through to refresh.

        async with self._lock:
            now = self._clock()
            if self._is_fresh(now):
                try:
                    return self._select(kid, algorithm)
                except InvalidTokenError:
                    if not self._refresh_allowed(now):
                        raise
            if not self._refresh_allowed(now):
                # A concurrent request just tried; use what we have or fail.
                if self._keys:
                    return self._select(kid, algorithm)
                raise AuthUnavailableError("Signing keys are not available.")
            try:
                await self._refresh()
            except AuthUnavailableError:
                # Warm cache: serve stale keys during a provider outage.
                if self._keys:
                    return self._select(kid, algorithm)
                raise
            return self._select(kid, algorithm)


def build_jwks_fetcher(
    jwks_url: str,
    *,
    timeout_seconds: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> KeyFetcher:
    """Return a fetcher that gets the JWKS document from validated settings."""

    async def fetch() -> Mapping[str, Any]:
        # Redirects are not followed: the URL is fixed and a redirect would add an
        # unvalidated hop.
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            transport=transport,
        ) as client:
            response = await client.get(jwks_url, headers={"Accept": "application/json"})
            response.raise_for_status()
            document = response.json()
        if not isinstance(document, dict):
            raise AuthUnavailableError("The JWKS document is not a JSON object.")
        return document

    return fetch
