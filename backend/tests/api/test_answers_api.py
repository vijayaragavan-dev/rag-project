"""Task 10 answer endpoint tests through the full middleware/error stack."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI
from tests.unit.test_grounding import chunk, retrieval

from app.api.routes.answers import get_grounding_service
from app.api.routes.retrieval import get_retrieval_service
from app.auth.context import AuthContext
from app.auth.deps import get_auth_context
from app.core.config import Settings
from app.main import create_app
from app.rag.generation.citations import VerifiedCitation
from app.rag.generation.errors import (
    GenerationConfigurationError,
    GenerationFailedError,
    GenerationTimeoutError,
    GenerationUnavailableError,
    InvalidCitationError,
)
from app.rag.generation.service import AnswerResult
from app.rag.retrieval.service import RetrievalResult

SECRET = "gemini-key-must-never-appear"


class FakeRetrievalService:
    def __init__(self, result: RetrievalResult) -> None:
        self.result = result
        self.calls: list[dict[str, object]] = []

    async def retrieve(self, auth: AuthContext, **kwargs: object) -> RetrievalResult:
        self.calls.append({"auth": auth, **kwargs})
        return self.result


class FakeGroundingService:
    def __init__(
        self, result: AnswerResult | None = None, *, error: Exception | None = None
    ) -> None:
        self.result = result
        self.error = error

    async def generate(self, retrieved: RetrievalResult) -> AnswerResult:
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


def _result(answer: str = "Retention is seven years [S1].") -> AnswerResult:
    citation = VerifiedCitation(
        citation_id="S1",
        document_id=chunk("S1").document_id,
        chunk_id=chunk("S1").chunk_id,
        document_name="policy.pdf",
        chunk_index=0,
        page_start=3,
        page_end=3,
        section="Retention",
        snippet="Records are retained for seven years.",
        score=0.9,
        content_hash="a" * 64,
    )
    return AnswerResult(
        answer=answer,
        citations=(citation,),
        insufficient_evidence=False,
        answer_generated=True,
        model="test-model",
        input_tokens=100,
        output_tokens=20,
        total_tokens=120,
        context_tokens=40,
        attempts=1,
        latency_ms=12,
    )


def _insufficient_result() -> AnswerResult:
    return AnswerResult(
        answer="The available documents do not contain enough information to answer this question.",
        citations=(),
        insufficient_evidence=True,
        answer_generated=False,
        model=None,
        input_tokens=None,
        output_tokens=None,
        total_tokens=None,
        context_tokens=0,
        attempts=0,
        latency_ms=0,
    )


def _app(
    retrieval_result: RetrievalResult | None = None,
    *,
    answer_result: AnswerResult | None = None,
    error: Exception | None = None,
    authenticated: bool = True,
) -> FastAPI:
    settings = Settings(_env_file=None, app_env="test", gemini_api_key=SECRET)
    app = create_app(settings)
    app.state.database = None
    app.state.embeddings = None
    app.dependency_overrides[get_retrieval_service] = lambda: FakeRetrievalService(
        retrieval_result or retrieval(chunk("S1"))
    )
    default_result = (
        _insufficient_result()
        if retrieval_result is not None and retrieval_result.insufficient_evidence
        else _result()
    )
    app.dependency_overrides[get_grounding_service] = lambda: FakeGroundingService(
        default_result if error is None and answer_result is None else answer_result, error=error
    )
    if authenticated:
        app.dependency_overrides[get_auth_context] = lambda: AuthContext(
            user_id=chunk("S1").document_id,
            role="authenticated",
            exp=datetime(2030, 1, 1, tzinfo=UTC),
        )
    return app


@asynccontextmanager
async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        yield client


async def test_unauthenticated_request_is_rejected() -> None:
    async with _client(_app(authenticated=False)) as client:
        response = await client.post("/api/v1/answers", json={"question": "q"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


@pytest.mark.parametrize(
    "payload",
    [
        {"question": ""},
        {"question": "q", "userId": "11111111-1111-1111-1111-111111111111"},
        {"question": "q", "documentIds": [str(chunk("S1").document_id)] * 21},
    ],
)
async def test_invalid_request_payloads(payload: dict[str, object]) -> None:
    async with _client(_app()) as client:
        response = await client.post("/api/v1/answers", json=payload)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_successful_answer_response_contract() -> None:
    async with _client(_app()) as client:
        response = await client.post("/api/v1/answers", json={"question": "retention?"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "answer",
        "citations",
        "insufficientEvidence",
        "answerGenerated",
        "model",
        "requestId",
        "usage",
        "contextTokens",
        "attempts",
        "latencyMs",
    }
    assert body["answerGenerated"] is True
    assert body["insufficientEvidence"] is False
    assert body["citations"][0]["citationId"] == "S1"
    assert body["requestId"] == response.headers["x-request-id"]
    assert response.headers["cache-control"] == "no-store"
    assert SECRET not in response.text


async def test_insufficient_evidence_response_does_not_generate() -> None:
    async with _client(_app(retrieval(insufficient=True))) as client:
        response = await client.post("/api/v1/answers", json={"question": "unknown"})

    assert response.status_code == 200
    body = response.json()
    assert body["insufficientEvidence"] is True
    assert body["answerGenerated"] is False
    assert body["citations"] == []
    assert "do not contain enough information" in body["answer"]


@pytest.mark.parametrize(
    "error,status,code",
    [
        (InvalidCitationError("bad"), 502, "generation_invalid_citation"),
        (GenerationTimeoutError("slow"), 504, "generation_timeout"),
        (GenerationUnavailableError(SECRET), 503, "generation_unavailable"),
        (GenerationFailedError(SECRET), 502, "generation_failed"),
        (GenerationConfigurationError(SECRET), 500, "generation_configuration_error"),
    ],
)
async def test_provider_failures_use_safe_envelopes(
    error: Exception, status: int, code: str
) -> None:
    async with _client(_app(error=error)) as client:
        response = await client.post("/api/v1/answers", json={"question": "q"})

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert SECRET not in response.text
    assert response.headers["x-request-id"] == response.json()["error"]["request_id"]


async def test_no_generator_configuration_fails_closed() -> None:
    settings = Settings(_env_file=None, app_env="test")
    app = create_app(settings)
    app.state.database = None
    app.state.embeddings = None

    async with _client(app) as client:
        response = await client.post("/api/v1/answers", json={"question": "q"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "generation_unavailable"
