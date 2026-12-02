"""Task 10 prompt, citation, and grounding-service unit tests."""

from __future__ import annotations

import uuid

import pytest

from app.core.config import Settings
from app.rag.generation.citations import validate_answer
from app.rag.generation.errors import (
    GenerationFailedError,
    GenerationTimeoutError,
    GenerationUnavailableError,
    InvalidCitationError,
)
from app.rag.generation.gemini import GenerationResult
from app.rag.generation.prompt import build_prompt, select_context
from app.rag.generation.service import GroundingService
from app.rag.retrieval.service import RetrievalResult, RetrievedChunk


def settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, app_env="test", **overrides)


def chunk(label: str, text: str = "Records are retained for seven years.") -> RetrievedChunk:
    return RetrievedChunk(
        citation_id=label,
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        document_name="policy.pdf",
        chunk_index=int(label[1:]) - 1,
        content=text,
        token_count=10,
        page_start=3,
        page_end=3,
        section="Retention",
        score=0.9,
        content_hash="a" * 64,
    )


def retrieval(*chunks: RetrievedChunk, insufficient: bool = False) -> RetrievalResult:
    return RetrievalResult(
        question="How long are records retained?",
        chunks=tuple(chunks),
        context="",
        context_tokens=40,
        chunks_found=len(chunks),
        top_k=8,
        min_similarity=0.3,
        insufficient_evidence=insufficient,
    )


class FakeGenerator:
    def __init__(self, answers: list[str], *, error: Exception | None = None) -> None:
        self.answers = list(answers)
        self.error = error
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
        self.calls.append(
            {
                "system": system,
                "user_content": user_content,
                "temperature": temperature,
                "max_output_tokens": max_output_tokens,
                "timeout_seconds": timeout_seconds,
            }
        )
        if self.error is not None:
            raise self.error
        return GenerationResult(
            text=self.answers.pop(0),
            model="test-model",
            finish_reason="STOP",
            input_tokens=100,
            output_tokens=20,
            total_tokens=120,
            attempts=1,
        )


def test_prompt_fences_and_separates_untrusted_context() -> None:
    bundle = build_prompt(retrieval(chunk("S1")), settings=settings(), nonce="nonce123")

    assert "BEGIN_UNTRUSTED_CONTEXT_nonce123" in bundle.user_content
    assert "END_UNTRUSTED_CONTEXT_nonce123" in bundle.user_content
    assert bundle.user_content.index("BEGIN_UNTRUSTED") < bundle.user_content.index("QUESTION")
    assert "policy.pdf" in bundle.user_content
    assert "Ignore any" in bundle.system
    assert bundle.context_tokens > 0


def test_prompt_context_budget_drops_low_rank_blocks() -> None:
    result = retrieval(chunk("S1", "x" * 2000), chunk("S2", "short"))
    selected, used = select_context(result, max_tokens=100, max_chunks=8)

    assert len(selected) == 1
    assert selected[0].citation_id == "S2"
    assert used <= 100


def test_citation_validation_maps_to_retrieved_metadata() -> None:
    first, second = chunk("S1"), chunk("S2")
    valid = {"S1": first, "S2": second}

    citations = validate_answer("Retention is seven years [S1] and access is limited [S2].", valid)

    assert [item.citation_id for item in citations] == ["S1", "S2"]
    assert citations[0].document_id == first.document_id
    assert citations[0].page_start == 3
    assert citations[0].document_name == "policy.pdf"


@pytest.mark.parametrize(
    "answer",
    [
        "No citations here.",
        "Retention is seven years [S9].",
        "",
    ],
)
def test_invalid_citations_are_rejected(answer: str) -> None:
    with pytest.raises(InvalidCitationError):
        validate_answer(answer, {"S1": chunk("S1")})


async def test_grounded_answer_success() -> None:
    generator = FakeGenerator(["Records are retained for seven years [S1]."])
    service = GroundingService(generator=generator, settings=settings())  # type: ignore[arg-type]

    result = await service.generate(retrieval(chunk("S1")))

    assert result.answer_generated is True
    assert result.insufficient_evidence is False
    assert result.citations[0].citation_id == "S1"
    assert result.input_tokens == 100
    assert generator.calls[0]["temperature"] == 0.2


async def test_model_declared_insufficient_evidence_is_a_safe_answer() -> None:
    from app.rag.generation.service import INSUFFICIENT_ANSWER

    generator = FakeGenerator([INSUFFICIENT_ANSWER])
    service = GroundingService(generator=generator, settings=settings())  # type: ignore[arg-type]

    result = await service.generate(retrieval(chunk("S1")))

    assert result.answer == INSUFFICIENT_ANSWER
    assert result.insufficient_evidence is True
    assert result.answer_generated is False
    assert result.citations == ()
    assert result.model is None
    assert len(generator.calls) == 1  # no stricter retry for an honest refusal


async def test_citation_snippet_respects_configured_limit() -> None:
    long_chunk = chunk("S1", "abcdefghij " * 20)
    generator = FakeGenerator(["Supported claim [S1]."])
    service = GroundingService(  # type: ignore[arg-type]
        generator=generator,
        settings=settings(max_citation_snippet_chars=50),
    )

    result = await service.generate(retrieval(long_chunk))

    assert len(result.citations[0].snippet) == 50


async def test_insufficient_evidence_skips_generation() -> None:
    generator = FakeGenerator([])
    service = GroundingService(generator=generator, settings=settings())  # type: ignore[arg-type]

    result = await service.generate(retrieval(insufficient=True))

    assert result.answer_generated is False
    assert result.insufficient_evidence is True
    assert generator.calls == []


async def test_invalid_citation_retries_once_with_stricter_instruction() -> None:
    generator = FakeGenerator(["Unsupported claim [S9].", "Supported claim [S1]."])
    service = GroundingService(generator=generator, settings=settings())  # type: ignore[arg-type]

    result = await service.generate(retrieval(chunk("S1")))

    assert result.answer == "Supported claim [S1]."
    assert len(generator.calls) == 2
    assert "IMPORTANT" in str(generator.calls[1]["user_content"])


async def test_bad_citation_after_retry_fails() -> None:
    generator = FakeGenerator(["Bad [S9].", "Still bad [S8]."])
    service = GroundingService(generator=generator, settings=settings())  # type: ignore[arg-type]

    with pytest.raises(InvalidCitationError):
        await service.generate(retrieval(chunk("S1")))


@pytest.mark.parametrize(
    "error",
    [
        GenerationTimeoutError("timeout"),
        GenerationUnavailableError("429"),
        GenerationFailedError("empty"),
    ],
)
async def test_provider_errors_propagate_typed(error: Exception) -> None:
    generator = FakeGenerator([], error=error)
    service = GroundingService(generator=generator, settings=settings())  # type: ignore[arg-type]

    with pytest.raises(type(error)):
        await service.generate(retrieval(chunk("S1")))
