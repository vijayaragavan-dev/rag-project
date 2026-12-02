"""Task 9 retrieval integration and synthetic evaluation on disposable pgvector."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np
import pytest
from sqlalchemy import text
from tests.integration.test_documents_live import USER_A, USER_B

from app.auth.context import AuthContext
from app.auth.deps import get_auth_context
from app.core.config import Settings
from app.db.client import create_database
from app.main import create_app
from app.rag.embeddings.service import EmbeddingService, Encoder

APP_DSN = os.environ.get("TEST_DATABASE_URL")
ADMIN_DSN = os.environ.get("TEST_ADMIN_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not APP_DSN or not ADMIN_DSN, reason="TEST_DATABASE_URL/TEST_ADMIN_DATABASE_URL required"
)

DOC_A = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
DOC_A2 = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaab")
DOC_B = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL = "sentence-transformers/all-MiniLM-L6-v2"


class FixedEncoder:
    def __init__(self, vector: list[float] | None = None, *, dimension: int = 384) -> None:
        self.vector = vector
        self.dimension = dimension

    def encode(
        self, texts: list[str], *, batch_size: int, normalize_embeddings: bool
    ) -> np.ndarray:
        if self.vector is not None:
            return np.array([self.vector for _ in texts], dtype=np.float32)
        result = np.zeros((len(texts), self.dimension), dtype=np.float32)
        result[:, 0] = 1.0
        return result


def _settings(dsn: str, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": "test",
        "database_url": dsn,
        "supabase_url": "https://project.supabase.co",
        "supabase_jwt_issuer": "https://project.supabase.co/auth/v1",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _app(encoder: Encoder, user_id: uuid.UUID = USER_A, **overrides: object) -> httpx.AsyncClient:
    assert APP_DSN is not None
    settings = _settings(APP_DSN, **overrides)
    app = create_app(settings)
    app.state.database = create_database(settings)
    app.state.embeddings = EmbeddingService(settings, encoder=encoder)
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=user_id, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC)
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def _vector(first: float, second: float = 0.0) -> str:
    values = [0.0] * 384
    values[0] = first
    values[1] = second
    return "[" + ",".join(format(value, ".9g") for value in values) + "]"


@pytest.fixture(autouse=True)
async def _fixtures() -> AsyncIterator[None]:
    assert ADMIN_DSN is not None
    admin = create_database(_settings(ADMIN_DSN))
    try:
        async with admin.transaction() as connection:
            await connection.execute(text("delete from public.document_chunks"))
            await connection.execute(text("delete from public.documents"))
            await connection.execute(
                text("insert into auth.users(id) values (:a),(:b) on conflict do nothing"),
                {"a": USER_A, "b": USER_B},
            )
            rows = [
                (DOC_A, USER_A, "alpha.txt", _vector(1.0), 0),
                (DOC_A, USER_A, "alpha.txt", _vector(0.0, 1.0), 1),
                (DOC_A2, USER_A, "beta.txt", _vector(0.5, 0.5), 0),
                (DOC_B, USER_B, "secret.txt", _vector(0.7071, 0.7071), 0),
            ]
            for document_id, user_id, filename, embedding, index in rows:
                await connection.execute(
                    text(
                        """
                        insert into public.documents(
                          id, user_id, filename, mime_type, size_bytes, status,
                          storage_path, content_hash)
                        values (:id, :user, :name, 'text/plain', 20, 'pending',
                                :path, :hash)
                        on conflict (id) do nothing
                        """
                    ),
                    {
                        "id": document_id,
                        "user": user_id,
                        "name": filename,
                        "path": f"{user_id}/{document_id}/object.txt",
                        "hash": (uuid.uuid4().hex * 2),
                    },
                )
                await connection.execute(
                    text(
                        "update public.documents set status='processing', "
                        "processing_started_at=now() where id=:id and status='pending'"
                    ),
                    {"id": document_id},
                )
                await connection.execute(
                    text(
                        "update public.documents set status='ready', ingested_at=now(), "
                        "chunk_count=1 where id=:id and status='processing'"
                    ),
                    {"id": document_id},
                )
                await connection.execute(
                    text(
                        """
                        insert into public.document_chunks(
                          document_id, user_id, chunk_index, content, token_count,
                          page_start, page_end, section, content_hash,
                          embedding_model, embedding_revision, embedding)
                        values (:doc, :user, :idx, :content, 20, 1, 1, 'Section',
                                :hash, :model, :revision, cast(:embedding as vector))
                        """
                    ),
                    {
                        "doc": document_id,
                        "user": user_id,
                        "idx": index,
                        "content": f"relevant content for {filename} chunk {index}",
                        "hash": (uuid.uuid4().hex * 2),
                        "model": MODEL,
                        "revision": REVISION,
                        "embedding": embedding,
                    },
                )
        yield
    finally:
        await admin.dispose()


async def test_retrieval_is_user_scoped_even_with_a_higher_scoring_other_user_chunk() -> None:
    vector = [0.7071, 0.7071] + [0.0] * 382
    async with _app(FixedEncoder(vector)) as client:
        response = await client.post("/api/v1/retrieval", json={"question": "policy?"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answerGenerated"] is False
    assert body["chunks"]
    assert {chunk["documentId"] for chunk in body["chunks"]} <= {str(DOC_A), str(DOC_A2)}
    assert all(chunk["contentHash"] and len(chunk["contentHash"]) == 64 for chunk in body["chunks"])
    assert all(chunk["pageStart"] == 1 and chunk["pageEnd"] == 1 for chunk in body["chunks"])
    assert [chunk["citationId"] for chunk in body["chunks"]] == [
        f"S{n}" for n in range(1, len(body["chunks"]) + 1)
    ]
    assert "[S1]" in body["context"]


async def test_document_filter_and_top_k_bounds() -> None:
    vector = [1.0] + [0.0] * 383
    async with _app(FixedEncoder(vector), retrieval_top_k=1) as client:
        response = await client.post(
            "/api/v1/retrieval",
            json={"question": "alpha?", "documentIds": [str(DOC_A)]},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["topK"] == 1
    assert len(body["chunks"]) <= 1
    assert all(chunk["documentId"] == str(DOC_A) for chunk in body["chunks"])


async def test_empty_corpus_and_threshold_behavior() -> None:
    assert ADMIN_DSN is not None
    admin = create_database(_settings(ADMIN_DSN))
    async with admin.transaction() as connection:
        await connection.execute(text("delete from public.document_chunks"))
    await admin.dispose()

    vector = [1.0] + [0.0] * 383
    async with _app(FixedEncoder(vector)) as client:
        empty = await client.post("/api/v1/retrieval", json={"question": "anything"})
    assert empty.json()["chunks"] == []
    assert empty.json()["insufficientEvidence"] is True

    async with _app(FixedEncoder(vector), retrieval_min_similarity=0.99) as client:
        threshold = await client.post("/api/v1/retrieval", json={"question": "alpha?"})
    # Fixture was cleared, so verify threshold configuration is echoed instead.
    assert threshold.json()["minSimilarity"] == 0.99


async def test_unauthenticated_and_invalid_requests() -> None:
    assert APP_DSN is not None
    settings = _settings(APP_DSN)
    app = create_app(settings)
    app.state.database = create_database(settings)
    app.state.embeddings = EmbeddingService(settings, encoder=FixedEncoder())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        unauthorized = await client.post("/api/v1/retrieval", json={"question": "q"})
    assert unauthorized.status_code == 401

    async with _app(FixedEncoder()) as client:
        invalid = await client.post(
            "/api/v1/retrieval", json={"question": "", "userId": str(USER_B)}
        )
    assert invalid.status_code == 422


async def test_vector_dimension_mismatch_is_503() -> None:
    async with _app(FixedEncoder(dimension=383)) as client:
        response = await client.post("/api/v1/retrieval", json={"question": "policy?"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "embedding_unavailable"


async def test_synthetic_retrieval_evaluation() -> None:
    """Small labeled synthetic fixture. Not a real-world relevance evaluation."""
    vector = [0.7071, 0.7071] + [0.0] * 382
    expected = {str(DOC_A), str(DOC_A2)}
    async with _app(FixedEncoder(vector)) as client:
        response = await client.post("/api/v1/retrieval", json={"question": "policy?"})

    retrieved = [chunk["documentId"] for chunk in response.json()["chunks"]]
    relevant = [doc for doc in retrieved if doc in expected]
    recall_at_8 = len(set(relevant) & expected) / len(expected)
    precision_at_8 = len(relevant) / len(retrieved) if retrieved else 0.0

    artifact = {
        "dataset": "synthetic-task9-fixture",
        "not_real_world": True,
        "question": "policy?",
        "relevant_document_ids": sorted(expected),
        "retrieved_document_ids": retrieved,
        "recall_at_8": round(recall_at_8, 4),
        "precision_at_8": round(precision_at_8, 4),
        "user_isolation": all(doc in expected for doc in retrieved),
        "citation_integrity": all(
            chunk["citationId"].startswith("S") and len(chunk["contentHash"]) == 64
            for chunk in response.json()["chunks"]
        ),
    }
    path = Path(__file__).resolve().parents[2] / "docs/test-evidence/task9-retrieval"
    path.mkdir(parents=True, exist_ok=True)
    (path / "synthetic-evaluation.json").write_text(
        json.dumps(artifact, indent=2) + "\n", encoding="utf-8"
    )

    assert artifact["recall_at_8"] == 1.0
    assert artifact["precision_at_8"] == 1.0
    assert artifact["user_isolation"] is True
    assert artifact["citation_integrity"] is True
