"""Storage adapter contract tests against a mocked provider HTTP surface.

No real Supabase URL, key, bucket, or object is used.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
import respx

from app.core.config import Settings
from app.storage.port import StorageUnavailableError, object_path
from app.storage.supabase_storage import SupabaseStorageAdapter

BASE = "https://project.supabase.co/storage/v1"
SECRET = "sb_secret_test_only_value"


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://project.supabase.co",
        supabase_secret_key=SECRET,
    )


def _path() -> str:
    return object_path(uuid4(), uuid4(), uuid4(), "txt")


def _adapter() -> SupabaseStorageAdapter:
    return SupabaseStorageAdapter(_settings())


@respx.mock
async def test_upload_uses_the_documented_endpoint_and_server_secret() -> None:
    path = _path()
    route = respx.post(f"{BASE}/object/documents/{path}").mock(
        return_value=httpx.Response(200, json={"Key": path})
    )

    await _adapter().upload(
        bucket="documents", path=path, content=b"hello", content_type="text/plain"
    )

    assert route.called
    request = route.calls[0].request
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    assert request.headers["content-type"] == "text/plain"
    assert request.headers["x-upsert"] == "false"
    assert request.content == b"hello"


@respx.mock
async def test_upload_failure_never_leaks_the_provider_body_or_key() -> None:
    path = _path()
    respx.post(f"{BASE}/object/documents/{path}").mock(
        return_value=httpx.Response(500, text=f"secret={SECRET} internal detail")
    )

    with pytest.raises(StorageUnavailableError) as excinfo:
        await _adapter().upload(
            bucket="documents", path=path, content=b"x", content_type="text/plain"
        )

    assert SECRET not in str(excinfo.value)
    assert "internal detail" not in str(excinfo.value)


@respx.mock
async def test_delete_treats_missing_object_as_success() -> None:
    path = _path()
    respx.delete(f"{BASE}/object/documents/{path}").mock(return_value=httpx.Response(404))

    await _adapter().delete(bucket="documents", path=path)


@respx.mock
async def test_delete_provider_failure_is_unavailable() -> None:
    path = _path()
    respx.delete(f"{BASE}/object/documents/{path}").mock(return_value=httpx.Response(500))

    with pytest.raises(StorageUnavailableError):
        await _adapter().delete(bucket="documents", path=path)


@respx.mock
async def test_signed_url_is_prefixed_and_gets_download_disposition() -> None:
    path = _path()
    route = respx.post(f"{BASE}/object/sign/documents/{path}").mock(
        return_value=httpx.Response(
            200,
            json={"signedURL": f"/object/sign/documents/{path}?token=fake-token"},
        )
    )

    url, expires_at = await _adapter().signed_download_url(
        bucket="documents",
        path=path,
        expires_in=60,
        download_filename="my report.txt",
    )

    assert route.called
    assert route.calls[0].request.content == b'{"expiresIn":60}'
    assert url.startswith(f"{BASE}/object/sign/documents/")
    assert "download=my+report.txt" in url
    assert 55 <= (expires_at - datetime.now(tz=UTC)).total_seconds() <= 61


@respx.mock
async def test_signed_url_with_a_malformed_response_fails_closed() -> None:
    path = _path()
    respx.post(f"{BASE}/object/sign/documents/{path}").mock(
        return_value=httpx.Response(200, json={"unexpected": True})
    )

    with pytest.raises(StorageUnavailableError):
        await _adapter().signed_download_url(
            bucket="documents", path=path, expires_in=60, download_filename="a.txt"
        )


async def test_unsafe_paths_are_rejected_before_any_request() -> None:
    adapter = _adapter()
    for path in (
        "../etc/passwd",
        "user/doc/../../secret.txt",
        "a/b/c.exe",
        f"{uuid4()}/{uuid4()}/{uuid4()}.pdf?token=x",
    ):
        with pytest.raises(StorageUnavailableError):
            await adapter.upload(
                bucket="documents", path=path, content=b"x", content_type="text/plain"
            )


async def test_missing_configuration_fails_closed() -> None:
    settings = Settings(_env_file=None, app_env="test")

    with pytest.raises(StorageUnavailableError):
        SupabaseStorageAdapter(settings)
