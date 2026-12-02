"""Automatic ingestion scheduling tests against the isolated local database."""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import numpy as np
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from tests.fixtures.storage import FakeStorage
from tests.integration.test_documents_live import USER_A

from app.auth.context import AuthContext
from app.auth.deps import get_auth_context
from app.core.config import Settings
from app.db.client import create_database
from app.main import create_app
from app.rag.embeddings.service import EmbeddingService

APP_DSN = os.environ.get("TEST_DATABASE_URL")
ADMIN_DSN = os.environ.get("TEST_ADMIN_DATABASE_URL")
WORKER_DSN = os.environ.get("TEST_WORKER_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not APP_DSN or not ADMIN_DSN or not WORKER_DSN,
    reason="TEST_DATABASE_URL/TEST_ADMIN_DATABASE_URL/TEST_WORKER_DATABASE_URL required",
)


class FastEncoder:
    def encode(
        self, texts: list[str], *, batch_size: int, normalize_embeddings: bool
    ) -> np.ndarray:
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        vectors[:, 0] = 1.0
        return vectors


def _settings(dsn: str, worker: str) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=dsn,
        database_worker_url=worker,
        supabase_url="https://project.supabase.co",
        supabase_jwt_issuer="https://project.supabase.co/auth/v1",
    )


@pytest.fixture(autouse=True)
async def _fixtures() -> AsyncIterator[None]:
    assert ADMIN_DSN is not None
    admin = create_database(_settings(ADMIN_DSN, ADMIN_DSN))
    try:
        async with admin.transaction() as connection:
            await connection.execute(text("delete from public.document_chunks"))
            await connection.execute(text("delete from public.documents"))
            await connection.execute(
                text("insert into auth.users(id) values (:a) on conflict do nothing"),
                {"a": USER_A},
            )
        yield
    finally:
        await admin.dispose()


def _app() -> FastAPI:
    assert APP_DSN is not None and WORKER_DSN is not None
    settings = _settings(APP_DSN, WORKER_DSN)
    app = create_app(settings)
    app.state.database = create_database(settings)
    app.state.worker_database = create_database(settings, dsn_override=settings.database_worker_url)
    app.state.storage = FakeStorage()
    app.state.embeddings = EmbeddingService(settings, encoder=FastEncoder())
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=USER_A, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC)
    )
    return app


async def _wait_ready(document_id: str, client: httpx.AsyncClient) -> dict[str, object]:
    for _ in range(40):
        response = await client.get(f"/api/v1/documents/{document_id}")
        body = response.json()
        if body.get("status") in {"ready", "failed"}:
            return body
        await asyncio.sleep(0.25)
    return body


async def test_upload_automatically_schedules_ingestion() -> None:

    app = _app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        created = await client.post(
            "/api/v1/documents",
            files={
                "file": ("auto.txt", b"Records are retained for seven years. " * 8, "text/plain")
            },
        )
        assert created.status_code == 201
        document_id = created.json()["id"]
        final = await _wait_ready(document_id, client)

    assert final["status"] == "ready", final
    assert final["chunkCount"] > 0
    assert app.state.ingestion_scheduler.active_count == 0


async def test_recovery_reschedules_pending_document() -> None:
    assert ADMIN_DSN is not None
    document_id = uuid.uuid4()
    admin = create_database(_settings(ADMIN_DSN, ADMIN_DSN))
    async with admin.transaction() as connection:
        await connection.execute(
            text(
                """
                insert into public.documents(
                  id, user_id, filename, mime_type, size_bytes, status, storage_path, content_hash)
                values (:id, :user, 'recover.txt', 'text/plain', 20, 'pending', :path, :hash)
                """
            ),
            {
                "id": document_id,
                "user": USER_A,
                "path": f"{USER_A}/{document_id}/object.txt",
                "hash": "c" * 64,
            },
        )

    app = _app()
    app.state.storage.objects[("documents", f"{USER_A}/{document_id}/object.txt")] = (
        b"Records are retained for seven years. " * 8
    )
    scheduled = await app.state.ingestion_scheduler.recover()
    assert scheduled == 1

    for _ in range(40):
        async with admin.acquire() as connection:
            result = await connection.execute(
                text("select status, chunk_count from public.documents where id=:id"),
                {"id": document_id},
            )
            row = result.mappings().one()
        if row["status"] in {"ready", "failed"}:
            break
        await asyncio.sleep(0.25)
    await admin.dispose()
    assert row["status"] == "ready"
    assert row["chunk_count"] > 0
