"""Retrieval request/response schemas. No generated answer is present."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, alias_generators

from app.rag.retrieval.service import RetrievalResult, RetrievedChunk

_CAMEL = ConfigDict(alias_generator=alias_generators.to_camel, populate_by_name=True)


class RetrievalRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid", alias_generator=alias_generators.to_camel, populate_by_name=True
    )

    question: str = Field(min_length=1, max_length=2000)
    document_ids: list[UUID] | None = Field(default=None, max_length=20)


class RetrievedChunkResponse(BaseModel):
    model_config = _CAMEL

    citation_id: str
    chunk_id: UUID
    document_id: UUID
    document_name: str
    chunk_index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section: str | None
    score: float
    content_hash: str
    source_available: bool = True

    @classmethod
    def from_chunk(cls, chunk: RetrievedChunk) -> RetrievedChunkResponse:
        return cls(
            citation_id=chunk.citation_id,
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            document_name=chunk.document_name,
            chunk_index=chunk.chunk_index,
            content=chunk.content,
            token_count=chunk.token_count,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            section=chunk.section,
            score=chunk.score,
            content_hash=chunk.content_hash,
        )


class RetrievalResponse(BaseModel):
    model_config = _CAMEL

    question: str
    chunks: list[RetrievedChunkResponse]
    context: str
    context_tokens: int
    chunks_found: int
    top_k: int
    min_similarity: float
    insufficient_evidence: bool
    answer_generated: bool = False

    @classmethod
    def from_result(cls, result: RetrievalResult) -> RetrievalResponse:
        return cls(
            question=result.question,
            chunks=[RetrievedChunkResponse.from_chunk(chunk) for chunk in result.chunks],
            context=result.context,
            context_tokens=result.context_tokens,
            chunks_found=result.chunks_found,
            top_k=result.top_k,
            min_similarity=result.min_similarity,
            insufficient_evidence=result.insufficient_evidence,
        )
