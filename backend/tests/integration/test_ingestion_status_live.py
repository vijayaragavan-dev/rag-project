"""Task 7 ingestion status transitions against disposable PostgreSQL."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from tests.integration.test_documents_live import USER_A, _settings

from app.auth.context import AuthContext
from app.db.claims import set_request_claims
from app.db.client import create_database
from app.db.repositories.documents import DocumentRepository

ADMIN_DSN = os.environ.get("TEST_ADMIN_DATABASE_URL")
APP_DSN = os.environ.get("TEST_DATABASE_URL")
WORKER_DSN = os.environ.get("TEST_WORKER_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not ADMIN_DSN or not APP_DSN or not WORKER_DSN,
    reason="TEST_DATABASE_URL/TEST_ADMIN_DATABASE_URL/TEST_WORKER_DATABASE_URL required",
)


@pytest.fixture(autouse=True)
async def _fixtures() -> AsyncIterator[None]:
    assert ADMIN_DSN is not None
    admin = create_database(_settings(ADMIN_DSN))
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


async def _new_document() -> uuid.UUID:
    assert ADMIN_DSN is not None
    document_id = uuid.uuid4()
    admin = create_database(_settings(ADMIN_DSN))
    try:
        async with admin.transaction() as connection:
            await connection.execute(
                text(
                    """
                    insert into public.documents(
                      id, user_id, filename, mime_type, size_bytes, storage_path, content_hash)
                    values (:id, :user, 'a.txt', 'text/plain', 5, :path, :hash)
                    """
                ),
                {
                    "id": document_id,
                    "user": USER_A,
                    "path": f"{USER_A}/{document_id}/object.txt",
                    "hash": "a" * 64,
                },
            )
    finally:
        await admin.dispose()
    return document_id


async def test_claim_fail_retry_and_complete_transitions() -> None:
    assert APP_DSN is not None and WORKER_DSN is not None
    document_id = await _new_document()
    auth = AuthContext(user_id=USER_A, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC))
    repository = DocumentRepository()
    database = create_database(_settings(APP_DSN))
    worker = create_database(_settings(WORKER_DSN))

    try:
        async with worker.transaction() as connection:
            await set_request_claims(connection, auth)
            claimed = await repository.increment_attempt(
                connection, document_id=document_id, user_id=USER_A
            )
        assert claimed is not None
        assert claimed.status == "processing"
        assert claimed.ingestion_attempts == 1

        async with worker.transaction() as connection:
            await set_request_claims(connection, auth)
            failed = await repository.fail_document(
                connection,
                document_id=document_id,
                user_id=USER_A,
                error_code="scanned_document",
                error_message="The PDF has no usable text layer.",
            )
        assert failed is not None
        assert failed.status == "failed"
        assert failed.error_code == "scanned_document"

        async with database.transaction() as connection:
            await set_request_claims(connection, auth)
            retried = await repository.retry(connection, document_id=document_id, user_id=USER_A)
        assert retried is not None
        assert retried.status == "pending"
        assert retried.error_code is None

        async with worker.transaction() as connection:
            await set_request_claims(connection, auth)
            rejected = await repository.complete_document(
                connection,
                document_id=document_id,
                user_id=USER_A,
                chunk_count=1,
                page_count=None,
            )
        assert rejected is None  # pending cannot jump to ready

        async with worker.transaction() as connection:
            await set_request_claims(connection, auth)
            await repository.increment_attempt(connection, document_id=document_id, user_id=USER_A)
            ready = await repository.complete_document(
                connection,
                document_id=document_id,
                user_id=USER_A,
                chunk_count=3,
                page_count=None,
            )
        assert ready is not None
        assert ready.status == "ready"
        assert ready.chunk_count == 3
    finally:
        await worker.dispose()
        await database.dispose()
