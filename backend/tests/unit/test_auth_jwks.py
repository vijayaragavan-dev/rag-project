from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import httpx
import pytest
import respx
from tests.fixtures.auth_keys import FakeClock, generate_signing_key

from app.auth.errors import AuthUnavailableError, InvalidTokenError
from app.auth.jwks import JwksKeyStore, build_jwks_fetcher

JWKS_URL = "https://project.supabase.co/auth/v1/.well-known/jwks.json"


def _store(
    fetch: Any,
    *,
    clock: FakeClock | None = None,
    ttl: int = 3600,
    min_refresh: int = 30,
) -> JwksKeyStore:
    return JwksKeyStore(
        fetch=fetch,
        cache_ttl_seconds=ttl,
        min_refresh_interval_seconds=min_refresh,
        clock=clock or FakeClock(),
    )


async def test_serves_a_cached_key_without_refetching() -> None:
    key = generate_signing_key("RS256")
    calls: list[int] = []

    async def fetch() -> Mapping[str, Any]:
        calls.append(1)
        return key.jwks_document

    store = _store(fetch)

    await store.get_key(key.kid, algorithm="RS256")
    await store.get_key(key.kid, algorithm="RS256")

    assert len(calls) == 1


async def test_unknown_kid_triggers_one_refresh_after_the_minimum_interval() -> None:
    first = generate_signing_key("RS256", kid="key-1")
    second = generate_signing_key("RS256", kid="key-2")
    clock = FakeClock()
    calls: list[int] = []

    async def fetch() -> Mapping[str, Any]:
        calls.append(1)
        return (
            first.jwks_document
            if len(calls) == 1
            else {"keys": [first.public_jwk, second.public_jwk]}
        )

    store = _store(fetch, clock=clock)
    await store.get_key(first.kid, algorithm="RS256")
    clock.advance(31)

    selected = await store.get_key(second.kid, algorithm="RS256")

    assert selected.key_id == "key-2"
    assert len(calls) == 2


async def test_unknown_kid_inside_the_minimum_interval_is_rejected_without_fetching() -> None:
    first = generate_signing_key("RS256", kid="key-1")
    second = generate_signing_key("RS256", kid="key-2")
    clock = FakeClock()
    calls: list[int] = []

    async def fetch() -> Mapping[str, Any]:
        calls.append(1)
        return first.jwks_document

    store = _store(fetch, clock=clock)
    await store.get_key(first.kid, algorithm="RS256")

    with pytest.raises(InvalidTokenError):
        await store.get_key(second.kid, algorithm="RS256")

    assert len(calls) == 1


async def test_expired_cache_refreshes_and_drops_removed_keys() -> None:
    old = generate_signing_key("RS256", kid="old")
    new = generate_signing_key("RS256", kid="new")
    clock = FakeClock()
    calls: list[int] = []

    async def fetch() -> Mapping[str, Any]:
        calls.append(1)
        return old.jwks_document if len(calls) == 1 else new.jwks_document

    store = _store(fetch, clock=clock, ttl=60)
    await store.get_key(old.kid, algorithm="RS256")
    clock.advance(61)

    selected = await store.get_key(new.kid, algorithm="RS256")
    assert selected.key_id == "new"
    assert len(calls) == 2

    clock.advance(61)
    with pytest.raises(InvalidTokenError):
        await store.get_key(old.kid, algorithm="RS256")


async def test_outage_with_a_warm_cache_serves_stale_keys() -> None:
    key = generate_signing_key("RS256")
    clock = FakeClock()
    calls: list[int] = []
    failing = False

    async def fetch() -> Mapping[str, Any]:
        calls.append(1)
        if failing:
            raise httpx.ConnectError("provider down")
        return key.jwks_document

    store = _store(fetch, clock=clock, ttl=60)
    await store.get_key(key.kid, algorithm="RS256")
    failing = True
    clock.advance(61)

    selected = await store.get_key(key.kid, algorithm="RS256")

    assert selected.key_id == key.kid
    assert len(calls) == 2


async def test_outage_with_an_empty_cache_is_auth_unavailable() -> None:
    async def fetch() -> Mapping[str, Any]:
        raise httpx.ConnectTimeout("provider down")

    store = _store(fetch)

    with pytest.raises(AuthUnavailableError):
        await store.get_key("any", algorithm="RS256")


async def test_symmetric_key_in_jwks_is_rejected() -> None:
    async def fetch() -> Mapping[str, Any]:
        return {"keys": [{"kty": "oct", "kid": "hmac", "k": "c2VjcmV0"}]}

    store = _store(fetch)

    with pytest.raises(AuthUnavailableError):
        await store.get_key("hmac", algorithm="RS256")


async def test_key_type_must_match_the_algorithm() -> None:
    ec_key = generate_signing_key("ES256", kid="ec")
    store = _store(lambda: _return(ec_key.jwks_document))

    with pytest.raises(InvalidTokenError):
        await store.get_key("ec", algorithm="RS256")


async def test_empty_or_malformed_documents_are_rejected() -> None:
    for document in ({"keys": []}, {"keys": "nope"}, {}):
        store = _store(lambda document=document: _return(document))
        with pytest.raises(AuthUnavailableError):
            await store.get_key("any", algorithm="RS256")


async def _return(document: Mapping[str, Any]) -> Mapping[str, Any]:
    return document


@respx.mock
async def test_http_fetcher_reads_the_configured_url() -> None:
    key = generate_signing_key("RS256")
    route = respx.get(JWKS_URL).mock(return_value=httpx.Response(200, json=key.jwks_document))
    fetch = build_jwks_fetcher(JWKS_URL, timeout_seconds=5)

    document = await fetch()

    assert route.called
    assert document["keys"][0]["kid"] == key.kid


@respx.mock
async def test_http_fetcher_maps_provider_errors_to_auth_unavailable() -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(500))
    store = JwksKeyStore(
        fetch=build_jwks_fetcher(JWKS_URL, timeout_seconds=5),
        cache_ttl_seconds=3600,
        min_refresh_interval_seconds=30,
    )

    with pytest.raises(AuthUnavailableError):
        await store.get_key("any", algorithm="RS256")


@respx.mock
async def test_http_fetcher_rejects_a_non_object_document() -> None:
    respx.get(JWKS_URL).mock(return_value=httpx.Response(200, text=json.dumps([1, 2])))
    fetch = build_jwks_fetcher(JWKS_URL, timeout_seconds=5)

    with pytest.raises(AuthUnavailableError):
        await fetch()
