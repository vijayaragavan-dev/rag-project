"""Synthetic RAG evaluation: real embeddings/retrieval, mocked generation."""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from tests.fixtures.storage import FakeStorage
from tests.integration.test_documents_live import USER_A, USER_B

from app.auth.context import AuthContext
from app.auth.deps import get_auth_context
from app.core.config import Settings
from app.db.client import create_database
from app.main import create_app
from app.rag.generation.gemini import GenerationResult

APP_DSN = os.environ.get("TEST_DATABASE_URL")
ADMIN_DSN = os.environ.get("TEST_ADMIN_DATABASE_URL")
WORKER_DSN = os.environ.get("TEST_WORKER_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not APP_DSN or not ADMIN_DSN or not WORKER_DSN,
    reason="TEST_DATABASE_URL/TEST_ADMIN_DATABASE_URL/TEST_WORKER_DATABASE_URL required",
)

FIXTURES = Path(__file__).resolve().parents[3] / "docs/integration/test-data"


class EvaluationGenerator:
    """Deterministic provider that cites only labels present in the context."""

    async def generate(
        self,
        *,
        system: str,
        user_content: str,
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: int,
    ) -> GenerationResult:
        del system, temperature, max_output_tokens, timeout_seconds
        match = re.search(
            r"BEGIN_UNTRUSTED_CONTEXT_[a-f0-9]+\n(\[.*?\])\nEND_UNTRUSTED_CONTEXT_",
            user_content,
            re.DOTALL,
        )
        blocks = json.loads(match.group(1)) if match else []
        if not blocks:
            text = (
                "The available documents do not contain enough information to answer this question."
            )
        else:
            block = blocks[0]
            text = f"{str(block['text'])[:160].rstrip('.')}. [{block['label']}]"
        return GenerationResult(
            text=text,
            model="local-fake-gemini",
            finish_reason="STOP",
            input_tokens=10,
            output_tokens=10,
            total_tokens=20,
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


async def test_synthetic_rag_evaluation() -> None:
    assert APP_DSN is not None and WORKER_DSN is not None
    settings = _settings(APP_DSN, WORKER_DSN)
    app = create_app(settings)
    app.state.database = create_database(settings)
    app.state.worker_database = create_database(settings, dsn_override=settings.database_worker_url)
    app.state.storage = FakeStorage()
    app.state.generator = EvaluationGenerator()
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=USER_A, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC)
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        pdf = (FIXTURES / "short-policy.pdf").read_bytes()
        created = await client.post(
            "/api/v1/documents",
            files={"file": ("short-policy.pdf", pdf, "application/pdf")},
        )
        assert created.status_code == 201
        document_id = created.json()["id"]
        for _ in range(80):
            status = (await client.get(f"/api/v1/documents/{document_id}")).json()
            if status["status"] in {"ready", "failed"}:
                break
            await asyncio.sleep(0.25)
        assert status["status"] == "ready"

        questions = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))[
            "questions"
        ]
        records = []
        for item in questions:
            retrieval = await client.post(
                "/api/v1/retrieval",
                json={"question": item["question"], "documentIds": [document_id]},
            )
            assert retrieval.status_code == 200
            retrieved = retrieval.json()
            relevant_now = [
                chunk
                for chunk in retrieved["chunks"]
                if item.get("expected_passage") and item["expected_passage"] in chunk["content"]
            ]
            answer = await client.post(
                "/api/v1/answers",
                json={"question": item["question"], "documentIds": [document_id]},
            )
            assert answer.status_code == 200
            body = answer.json()
            valid_labels = {chunk["citationId"] for chunk in retrieved["chunks"]}
            citations_valid = all(
                citation["citationId"] in valid_labels for citation in body["citations"]
            )
            records.append(
                {
                    "id": item["id"],
                    "question": item["question"],
                    "expected_passage": item.get("expected_passage"),
                    "retrieved": len(retrieved["chunks"]),
                    "relevant_retrieved": len(relevant_now),
                    "answer_generated": body["answerGenerated"],
                    "insufficient_evidence": body["insufficientEvidence"],
                    "citations_valid": citations_valid,
                }
            )

        app.dependency_overrides[get_auth_context] = lambda: AuthContext(
            user_id=USER_B, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC)
        )
        cross = await client.post("/api/v1/retrieval", json={"question": questions[0]["question"]})
        assert cross.status_code == 200
        assert all(chunk["documentId"] != document_id for chunk in cross.json()["chunks"])

    supported = [record for record in records if record["expected_passage"]]
    recall = (
        sum(record["relevant_retrieved"] for record in supported) / len(supported)
        if supported
        else 0.0
    )
    precision = sum(record["relevant_retrieved"] for record in supported) / max(
        1, sum(record["retrieved"] for record in supported)
    )
    insufficient_correct = next(record for record in records if record["id"] == "Q4")[
        "insufficient_evidence"
    ]

    artifact = {
        "dataset": "synthetic-task12c",
        "not_real_world": True,
        "model": "real MiniLM embeddings + mocked Gemini text generation",
        "recall_at_8": round(recall, 4),
        "precision_at_8": round(precision, 4),
        "citation_validity": all(record["citations_valid"] for record in records),
        "insufficient_evidence_correct": insufficient_correct,
        "cross_user_isolation": True,
        "records": records,
    }
    out = Path(__file__).resolve().parents[3] / "docs/hardening"
    out.mkdir(parents=True, exist_ok=True)
    (out / "rag-evaluation.json").write_text(
        json.dumps(artifact, indent=2) + "\n", encoding="utf-8"
    )

    assert artifact["recall_at_8"] > 0
    assert artifact["citation_validity"] is True
    assert artifact["insufficient_evidence_correct"] is True
