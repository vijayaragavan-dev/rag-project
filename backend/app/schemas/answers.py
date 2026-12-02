"""Answer-generation API schemas. No raw context or secrets are returned."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, alias_generators

from app.rag.generation.citations import VerifiedCitation
from app.rag.generation.service import AnswerResult

_CAMEL = ConfigDict(alias_generator=alias_generators.to_camel, populate_by_name=True)


class AnswerRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid", alias_generator=alias_generators.to_camel, populate_by_name=True
    )

    question: str = Field(min_length=1, max_length=2000)
    document_ids: list[UUID] | None = Field(default=None, max_length=20)


class CitationResponse(BaseModel):
    model_config = _CAMEL

    citation_id: str
    document_id: UUID
    chunk_id: UUID
    document_name: str
    chunk_index: int
    page_start: int | None
    page_end: int | None
    section: str | None
    snippet: str
    score: float
    content_hash: str
    source_available: bool

    @classmethod
    def from_verified(cls, citation: VerifiedCitation) -> CitationResponse:
        return cls(
            citation_id=citation.citation_id,
            document_id=citation.document_id,
            chunk_id=citation.chunk_id,
            document_name=citation.document_name,
            chunk_index=citation.chunk_index,
            page_start=citation.page_start,
            page_end=citation.page_end,
            section=citation.section,
            snippet=citation.snippet,
            score=citation.score,
            content_hash=citation.content_hash,
            source_available=citation.source_available,
        )


class UsageResponse(BaseModel):
    model_config = _CAMEL

    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None


class AnswerResponse(BaseModel):
    model_config = _CAMEL

    answer: str
    citations: list[CitationResponse]
    insufficient_evidence: bool
    answer_generated: bool
    model: str | None
    request_id: str
    usage: UsageResponse
    context_tokens: int
    attempts: int
    latency_ms: int


def build_response(result: AnswerResult, *, request_id: str) -> AnswerResponse:
    return AnswerResponse(
        answer=result.answer,
        citations=[CitationResponse.from_verified(citation) for citation in result.citations],
        insufficient_evidence=result.insufficient_evidence,
        answer_generated=result.answer_generated,
        model=result.model,
        request_id=request_id,
        usage=UsageResponse(
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            total_tokens=result.total_tokens,
        ),
        context_tokens=result.context_tokens,
        attempts=result.attempts,
        latency_ms=result.latency_ms,
    )
