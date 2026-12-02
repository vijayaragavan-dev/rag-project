"""Task 10 full grounded-generation flow with mocked Gemini and local DB."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import numpy as np
import pytest
from sqlalchemy import text
from tests.fixtures.storage import FakeStorage
from tests.integration.test_documents_live import USER_A, USER_B

from app.auth.context import AuthContext
from app.auth.deps import get_auth_context
from app.core.config import Settings
from app.db.client import create_database
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.documents import DocumentRepository
from app.main import create_app
from app.rag.embeddings.service import EmbeddingService
from app.rag.generation.gemini import GenerationResult
from app.services.ingestion import IngestionService

APP_DSN = os.environ.get("TEST_DATABASE_URL")
ADMIN_DSN = os.environ.get("TEST_ADMIN_DATABASE_URL")
WORKER_DSN = os.environ.get("TEST_WORKER_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not APP_DSN or not ADMIN_DSN or not WORKER_DSN,
    reason="TEST_DATABASE_URL/TEST_ADMIN_DATABASE_URL/TEST_WORKER_DATABASE_URL required",
)


class DeterministicEncoder:
    def encode(
        self, texts: list[str], *, batch_size: int, normalize_embeddings: bool
    ) -> np.ndarray:
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        vectors[:, 0] = 1.0
        return vectors


class MockGemini:
    """Provider stand-in; no network call is made."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.calls: list[dict[str, object]] = []

    async def generate(
        self,
        *,
        system: str,
        user_content: str,
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: int,
    ) -> GenerationResult:
        self.calls.append({"system": system, "user_content": user_content})
        return GenerationResult(
            text=self.answer,
            model="mock-gemini",
            finish_reason="STOP",
            input_tokens=10,
            output_tokens=5,
            total_tokens=15,
            attempts=1,
        )


def _settings(dsn: str, worker: str) -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=dsn,
        database_worker_url=worker,
        supabase_url="https://project.supabase.co",
        supabase_jwt_issuer="https://project.supabase.co/auth/v1",
        gemini_api_key="test-only-key",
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
                text("insert into auth.users(id) values (:a),(:b) on conflict do nothing"),
                {"a": USER_A, "b": USER_B},
            )
        yield
    finally:
        await admin.dispose()


async def test_upload_ingest_retrieve_and_generate_with_cross_user_isolation() -> None:
    assert APP_DSN is not None and WORKER_DSN is not None
    settings = _settings(APP_DSN, WORKER_DSN)
    gemini = MockGemini("Records are retained for seven years [S1].")
    app = create_app(settings)
    app.state.database = create_database(settings)
    app.state.worker_database = create_database(settings, dsn_override=settings.database_worker_url)
    app.state.storage = FakeStorage()
    app.state.ingestion_scheduler = None
    app.state.embeddings = EmbeddingService(settings, encoder=DeterministicEncoder())
    app.state.generator = gemini

    def auth_for(user_id: uuid.UUID) -> AuthContext:
        return AuthContext(
            user_id=user_id, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC)
        )

    app.dependency_overrides[get_auth_context] = lambda: auth_for(USER_A)
    content = b"Records are retained for seven years. " * 5
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        created = await client.post(
            "/api/v1/documents",
            files={"file": ("policy.txt", content, "text/plain")},
        )
        assert created.status_code == 201
        document_id = uuid.UUID(created.json()["id"])

        worker = create_database(settings, dsn_override=settings.database_worker_url)
        ingestion = IngestionService(
            worker_database=worker,
            documents=DocumentRepository(),
            chunks=ChunkRepository(settings.embedding_dimension),
            embeddings=EmbeddingService(settings, encoder=DeterministicEncoder()),
            settings=settings,
        )
        stored = next(iter(app.state.storage.objects.values()))
        assert (
            await ingestion.ingest(auth_for(USER_A), document_id=document_id, content=stored)
        ).record.status == "ready"
        await worker.dispose()

        answer = await client.post(
            "/api/v1/answers", json={"question": "How long are records retained?"}
        )
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert body["answerGenerated"] is True
        assert body["citations"][0]["documentId"] == str(document_id)
        assert body["citations"][0]["citationId"] == "S1"
        assert body["requestId"] == answer.headers["x-request-id"]
        assert "test-only-key" not in answer.text
        assert len(gemini.calls) == 1
        assert "[S1]" in str(gemini.calls[0]["user_content"])

        app.dependency_overrides[get_auth_context] = lambda: auth_for(USER_B)
        other = await client.post(
            "/api/v1/answers", json={"question": "How long are records retained?"}
        )
        assert other.status_code == 200
        assert other.json()["answerGenerated"] is False
        assert all(
            citation["documentId"] != str(document_id) for citation in other.json()["citations"]
        )
