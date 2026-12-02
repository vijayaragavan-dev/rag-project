"""Disposable PostgreSQL integration tests for the document API.

Skipped unless TEST_DATABASE_URL and TEST_ADMIN_DATABASE_URL are set. Never
contacts Supabase. The first DSN connects as `app_user` so RLS is active; the
second is a local superuser DSN used only to seed `auth.users` and clean up.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from tests.fixtures.storage import FakeStorage

from app.auth.context import AuthContext
from app.auth.deps import get_auth_context
from app.core.config import Settings
from app.db.client import create_database
from app.main import create_app

APP_DSN = os.environ.get("TEST_DATABASE_URL")
ADMIN_DSN = os.environ.get("TEST_ADMIN_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not APP_DSN or not ADMIN_DSN,
    reason="TEST_DATABASE_URL and TEST_ADMIN_DATABASE_URL are required",
)

USER_A = uuid.UUID("11111111-1111-1111-1111-111111111111")
USER_B = uuid.UUID("22222222-2222-2222-2222-222222222222")


def _settings(dsn: str) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=dsn,
        supabase_url="https://project.supabase.co",
        supabase_jwt_issuer="https://project.supabase.co/auth/v1",
    )


def _context(user_id: uuid.UUID) -> AuthContext:
    return AuthContext(user_id=user_id, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC))


def _app(storage: FakeStorage | None = None) -> FastAPI:
    assert APP_DSN is not None
    app = create_app(_settings(APP_DSN))
    app.state.database = create_database(_settings(APP_DSN))
    app.state.storage = storage or FakeStorage()
    app.state.ingestion_scheduler = None
    return app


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


@pytest.mark.asyncio
async def test_upload_list_get_and_isolation() -> None:
    app = _app()
    app.dependency_overrides[get_auth_context] = lambda: _context(USER_A)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"hello world", "text/plain")},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["filename"] == "notes.txt"
        assert body["status"] == "pending"
        assert "storagePath" not in body and "contentHash" not in body and "userId" not in body
        assert created.headers["location"] == f"/api/v1/documents/{body['id']}"

        listed = await client.get("/api/v1/documents")
        assert listed.status_code == 200
        assert listed.json()["total"] == 1
        assert listed.json()["items"][0]["id"] == body["id"]

        fetched = await client.get(f"/api/v1/documents/{body['id']}")
        assert fetched.status_code == 200

        duplicate = await client.post(
            "/api/v1/documents",
            files={"file": ("again.txt", b"hello world", "text/plain")},
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "duplicate_document"
        assert duplicate.json()["error"]["details"]["documentId"] == body["id"]

        app.dependency_overrides[get_auth_context] = lambda: _context(USER_B)
        other_list = await client.get("/api/v1/documents")
        assert other_list.json() == {"items": [], "total": 0, "limit": 20, "offset": 0}
        other_get = await client.get(f"/api/v1/documents/{body['id']}")
        assert other_get.status_code == 404
        assert other_get.json()["error"]["code"] == "document_not_found"
        other_retry = await client.post(f"/api/v1/documents/{body['id']}/retry")
        assert other_retry.status_code == 404
        other_delete = await client.delete(f"/api/v1/documents/{body['id']}")
        assert other_delete.status_code == 404
        other_download = await client.get(f"/api/v1/documents/{body['id']}/download-url")
        assert other_download.status_code == 404


async def test_validation_pagination_and_retry() -> None:
    app = _app()
    app.dependency_overrides[get_auth_context] = lambda: _context(USER_A)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        bad_uuid = await client.get("/api/v1/documents/not-a-uuid")
        assert bad_uuid.status_code == 422

        bad_status = await client.get("/api/v1/documents?status=deleting")
        assert bad_status.status_code == 422

        bad_limit = await client.get("/api/v1/documents?limit=101")
        assert bad_limit.status_code == 422

        bad_type = await client.post(
            "/api/v1/documents",
            files={"file": ("bad.exe", b"MZ\x90\x00", "application/octet-stream")},
        )
        assert bad_type.status_code == 415

        created = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"retry me", "text/plain")},
        )
        document_id = created.json()["id"]

        not_retryable = await client.post(f"/api/v1/documents/{document_id}/retry")
        assert not_retryable.status_code == 409
        assert not_retryable.json()["error"]["code"] == "document_not_retryable"

        not_ready = await client.get(f"/api/v1/documents/{document_id}/download-url")
        assert not_ready.status_code == 409
        assert not_ready.json()["error"]["code"] == "document_not_ready"

        paged = await client.get("/api/v1/documents?limit=1&offset=1")
        assert paged.json() == {"items": [], "total": 1, "limit": 1, "offset": 1}


async def test_delete_lifecycle_removes_row_and_object() -> None:
    storage = FakeStorage()
    app = _app(storage)
    app.dependency_overrides[get_auth_context] = lambda: _context(USER_A)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"delete me", "text/plain")},
        )
        document_id = created.json()["id"]
        assert len(storage.objects) == 1

        deleted = await client.delete(f"/api/v1/documents/{document_id}")
        assert deleted.status_code == 204
        assert storage.objects == {}
        assert (await client.get(f"/api/v1/documents/{document_id}")).status_code == 404
        assert (await client.delete(f"/api/v1/documents/{document_id}")).status_code == 404


async def test_storage_failure_leaves_deleting_state() -> None:
    storage = FakeStorage(fail_delete=True)
    app = _app(storage)
    app.dependency_overrides[get_auth_context] = lambda: _context(USER_A)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        created = await client.post(
            "/api/v1/documents",
            files={"file": ("notes.txt", b"keep object", "text/plain")},
        )
        document_id = created.json()["id"]

        failed = await client.delete(f"/api/v1/documents/{document_id}")
        assert failed.status_code == 503
        assert failed.json()["error"]["code"] == "storage_cleanup_pending"
        assert failed.headers["retry-after"] == "5"

        # A deleting row is hidden from GET but retried delete is idempotent.
        assert (await client.get(f"/api/v1/documents/{document_id}")).status_code == 404
        storage.fail_delete = False
        retried = await client.delete(f"/api/v1/documents/{document_id}")
        assert retried.status_code == 202
        assert retried.json()["status"] == "deleting"
        assert storage.objects == {}
        assert (await client.get(f"/api/v1/documents/{document_id}")).status_code == 404
