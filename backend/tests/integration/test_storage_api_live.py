"""Task 6 API-level Storage behavior against the disposable local database.

Skipped unless TEST_DATABASE_URL and TEST_ADMIN_DATABASE_URL are set. Storage is
a local test double; no Supabase Storage endpoint is contacted.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import text
from tests.fixtures.storage import FakeStorage
from tests.integration.test_documents_live import USER_A, USER_B, _app, _context, _settings

from app.auth.deps import get_auth_context
from app.db.client import create_database

APP_DSN = os.environ.get("TEST_DATABASE_URL")
ADMIN_DSN = os.environ.get("TEST_ADMIN_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not APP_DSN or not ADMIN_DSN,
    reason="TEST_DATABASE_URL and TEST_ADMIN_DATABASE_URL are required",
)

OBJECT_PATH_PATTERN = re.compile(r"^[0-9a-f-]{36}/[0-9a-f-]{36}/[0-9a-f-]{36}\.(pdf|docx|txt)$")


@pytest.fixture(autouse=True)
async def _fixtures() -> AsyncIterator[None]:
    assert ADMIN_DSN is not None
    admin = create_database(_settings(ADMIN_DSN))
    try:
        async with admin.transaction() as connection:
            await connection.execute(text("delete from public.messages"))
            await connection.execute(text("delete from public.conversations"))
            await connection.execute(text("delete from public.document_chunks"))
            await connection.execute(text("delete from public.documents"))
            await connection.execute(
                text("insert into auth.users(id) values (:a),(:b) on conflict do nothing"),
                {"a": USER_A, "b": USER_B},
            )
        yield
    finally:
        await admin.dispose()


async def _client(storage: FakeStorage | None, user_id: uuid.UUID = USER_A):
    app = _app(storage)
    app.state.ingestion_scheduler = None
    app.dependency_overrides[get_auth_context] = lambda: _context(user_id)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


async def _seed_ready(document_id: str, storage: FakeStorage) -> None:
    assert ADMIN_DSN is not None
    path = next(iter(storage.objects))[1]
    admin = create_database(_settings(ADMIN_DSN))
    try:
        async with admin.transaction() as connection:
            await connection.execute(
                text(
                    "update public.documents set status='processing', processing_started_at=now() "
                    "where id=:id"
                ),
                {"id": document_id},
            )
            await connection.execute(
                text(
                    "update public.documents set status='ready', ingested_at=now(), chunk_count=1 "
                    "where id=:id"
                ),
                {"id": document_id},
            )
    finally:
        await admin.dispose()
    # Re-key the fake object to the path stored by the document if needed.
    if (("documents", path)) not in storage.objects:
        storage.objects[("documents", path)] = b"ready"


async def test_unauthenticated_upload_is_rejected_before_storage() -> None:
    storage = FakeStorage()
    app = _app(storage)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert storage.objects == {}


async def test_missing_storage_configuration_returns_503() -> None:
    app = _app(None)
    app.state.storage = None
    app.dependency_overrides[get_auth_context] = lambda: _context(USER_A)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "storage_unavailable"


@pytest.mark.parametrize(
    "filename,mime,status,code",
    [
        ("bad.exe", "application/octet-stream", 415, "unsupported_media_type"),
        ("notes.pdf", "text/plain", 415, "unsupported_media_type"),
        ("notes.txt", "text/plain", 413, "upload_too_large"),
    ],
)
async def test_upload_validation(filename: str, mime: str, status: int, code: str) -> None:
    storage = FakeStorage()
    content = b"x" * (21 * 1024 * 1024) if status == 413 else b"%PDF-1.7 test"
    async with await _client(storage) as client:
        response = await client.post("/api/v1/documents", files={"file": (filename, content, mime)})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert storage.objects == {}


async def test_malicious_filename_is_sanitized_and_object_path_is_safe() -> None:
    storage = FakeStorage()
    async with await _client(storage) as client:
        response = await client.post(
            "/api/v1/documents",
            files={"file": ("..\\..\\evil.txt", b"safe bytes", "text/plain")},
        )
    assert response.status_code == 201
    assert response.json()["filename"] == "evil.txt"
    path = next(iter(storage.objects))[1]
    assert OBJECT_PATH_PATTERN.fullmatch(path), path
    assert ".." not in path


async def test_storage_upload_failure_leaves_no_document_row() -> None:
    storage = FakeStorage(fail_upload=True)
    async with await _client(storage) as client:
        response = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        listed = await client.get("/api/v1/documents")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "storage_unavailable"
    assert listed.json()["total"] == 0
    assert storage.objects == {}


async def test_signed_url_is_short_lived_and_no_store() -> None:
    storage = FakeStorage()
    async with await _client(storage) as client:
        created = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"ready content", "text/plain")},
        )
        document_id = created.json()["id"]
        await _seed_ready(document_id, storage)
        response = await client.get(f"/api/v1/documents/{document_id}/download-url")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["url"]
    assert re.search(r"expires=60", body["url"])
    seconds = (datetime.fromisoformat(body["expiresAt"]) - datetime.now(tz=UTC)).total_seconds()
    assert 55 <= seconds <= 61


async def test_signing_failure_returns_503_without_a_url() -> None:
    storage = FakeStorage(fail_signing=True)
    async with await _client(storage) as client:
        created = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"ready content", "text/plain")},
        )
        document_id = created.json()["id"]
        await _seed_ready(document_id, storage)
        response = await client.get(f"/api/v1/documents/{document_id}/download-url")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "storage_unavailable"
    assert "url" not in response.json()


async def test_no_direct_client_storage_policy_exists() -> None:
    assert ADMIN_DSN is not None
    admin = create_database(_settings(ADMIN_DSN))
    try:
        async with admin.acquire() as connection:
            result = await connection.execute(
                text("select count(*) from pg_policies where schemaname='storage'")
            )
            assert result.scalar_one() == 0
    finally:
        await admin.dispose()
