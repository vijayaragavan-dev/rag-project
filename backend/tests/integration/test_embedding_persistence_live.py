"""Task 8 embedding persistence against disposable PostgreSQL/pgvector."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import numpy as np
import pytest
from sqlalchemy import text
from tests.integration.test_documents_live import USER_A, _settings

from app.auth.context import AuthContext
from app.db.claims import set_request_claims
from app.db.client import create_database
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.documents import DocumentRepository
from app.rag.embeddings.service import EmbeddingService, Encoder
from app.services.ingestion import IngestionService

ADMIN_DSN = os.environ.get("TEST_ADMIN_DATABASE_URL")
WORKER_DSN = os.environ.get("TEST_WORKER_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not ADMIN_DSN or not WORKER_DSN,
    reason="TEST_ADMIN_DATABASE_URL/TEST_WORKER_DATABASE_URL required",
)


class DeterministicEncoder:
    """No model download; one non-zero dimension per chunk."""

    def encode(
        self, texts: list[str], *, batch_size: int, normalize_embeddings: bool
    ) -> np.ndarray:
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        for index in range(len(texts)):
            vectors[index, index % 384] = 1.0
        return vectors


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


async def test_ingest_persists_chunks_with_metadata_and_marks_ready() -> None:
    assert ADMIN_DSN is not None and WORKER_DSN is not None
    document_id = uuid.uuid4()
    admin = create_database(_settings(ADMIN_DSN))
    async with admin.transaction() as connection:
        await connection.execute(
            text(
                """
                insert into public.documents(
                  id, user_id, filename, mime_type, size_bytes, storage_path, content_hash)
                values (:id, :user, 'notes.txt', 'text/plain', :size, :path, :hash)
                """
            ),
            {
                "id": document_id,
                "user": USER_A,
                "size": 240,
                "path": f"{USER_A}/{document_id}/object.txt",
                "hash": "b" * 64,
            },
        )

    settings = _settings(WORKER_DSN)
    worker = create_database(settings)
    encoder: Encoder = DeterministicEncoder()
    service = IngestionService(
        worker_database=worker,
        documents=DocumentRepository(),
        chunks=ChunkRepository(settings.embedding_dimension),
        embeddings=EmbeddingService(settings, encoder=encoder),
        settings=settings,
    )
    auth = AuthContext(user_id=USER_A, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC))
    content = ("Policy paragraph. " * 60).encode("utf-8")

    try:
        result = await service.ingest(auth, document_id=document_id, content=content)

        assert result.record.status == "ready"
        assert result.record.chunk_count == result.chunks_written
        assert result.chunks_written > 0

        async with admin.acquire() as connection:
            rows = await connection.execute(
                text(
                    """
                    select chunk_index, content_hash, embedding_model, embedding_revision,
                           vector_dims(embedding) as dims, user_id
                    from public.document_chunks where document_id = :id order by chunk_index
                    """
                ),
                {"id": document_id},
            )
            persisted = list(rows.mappings())
        assert len(persisted) == result.chunks_written
        assert all(row["dims"] == 384 for row in persisted)
        assert all(row["user_id"] == USER_A for row in persisted)
        assert all(
            row["embedding_model"] == settings.embedding_model
            and row["embedding_revision"] == settings.embedding_model_revision
            for row in persisted
        )
        assert all(len(row["content_hash"]) == 64 for row in persisted)

        # Retry-safe: the same (document_id, chunk_index) keys do not duplicate rows.
        async with worker.transaction() as connection:
            await set_request_claims(connection, auth, issuer=settings.jwt_issuer)
            inserted = await service._chunks.insert_many(
                connection,
                document_id=document_id,
                user_id=USER_A,
                chunks=list(result.processed.chunks),
                embeddings=[[0.0] * 384 for _ in result.processed.chunks],
                model=settings.embedding_model,
                revision=settings.embedding_model_revision,
                chunk_id_factory=lambda _index: uuid.uuid4(),
            )
        assert inserted == 0
        async with admin.acquire() as connection:
            count = await connection.execute(
                text("select count(*) from public.document_chunks where document_id = :id"),
                {"id": document_id},
            )
            assert count.scalar_one() == result.chunks_written
    finally:
        await worker.dispose()
        await admin.dispose()
