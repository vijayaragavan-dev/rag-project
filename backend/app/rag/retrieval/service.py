"""Retrieval stages: validate -> embed -> search -> validate -> assemble."""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass

from app.auth.context import AuthContext
from app.core.config import Settings
from app.core.errors import AppError
from app.db.claims import set_request_claims
from app.db.client import Database
from app.db.repositories.retrieval import RetrievalRepository
from app.rag.chunking.chunker import estimate_tokens
from app.rag.embeddings.service import EmbeddingService, EmbeddingUnavailableError

logger = logging.getLogger("app.retrieval")

_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    citation_id: str
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_name: str
    chunk_index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section: str | None
    score: float
    content_hash: str


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    question: str
    chunks: tuple[RetrievedChunk, ...]
    context: str
    context_tokens: int
    chunks_found: int
    top_k: int
    min_similarity: float
    insufficient_evidence: bool


class InvalidCitationError(ValueError):
    """A database row could not be trusted as a citation target."""


def _to_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int | str | float):
        raise InvalidCitationError(f"A retrieval row had an invalid {field}.")
    return int(value)


def _to_float(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise InvalidCitationError(f"A retrieval row had an invalid {field}.")
    return float(value)


def validate_row(row: dict[str, object]) -> RetrievedChunk:
    """Accept only rows that map to a real, fully described chunk."""
    try:
        chunk_id = uuid.UUID(str(row["chunk_id"]))
        document_id = uuid.UUID(str(row["document_id"]))
        document_name = str(row["document_name"])
        chunk_index = _to_int(row["chunk_index"], "chunk index")
        content = str(row["content"])
        token_count = _to_int(row["token_count"], "token count")
        score = _to_float(row["similarity"], "score")
        content_hash = str(row["content_hash"])
        page_start = row["page_start"]
        page_end = row["page_end"]
        section = row["section"]
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidCitationError("A retrieval row had an invalid shape.") from exc

    if not document_name.strip() or not content.strip():
        raise InvalidCitationError("A retrieval row was empty.")
    if chunk_index < 0 or not 1 <= token_count <= 256:
        raise InvalidCitationError("A retrieval row had invalid chunk metadata.")
    if not 0.0 <= score <= 1.0:
        raise InvalidCitationError("A retrieval row had an invalid score.")
    if not _HASH_PATTERN.fullmatch(content_hash):
        raise InvalidCitationError("A retrieval row had an invalid content hash.")
    if (page_start is None) != (page_end is None):
        raise InvalidCitationError("A retrieval row had a partial page range.")
    if page_start is not None and (
        not isinstance(page_start, int)
        or not isinstance(page_end, int)
        or page_start < 1
        or page_end < page_start
    ):
        raise InvalidCitationError("A retrieval row had an invalid page range.")
    if section is not None and (not isinstance(section, str) or not section.strip()):
        raise InvalidCitationError("A retrieval row had an invalid section.")

    return RetrievedChunk(
        citation_id="",
        chunk_id=chunk_id,
        document_id=document_id,
        document_name=document_name,
        chunk_index=chunk_index,
        content=content,
        token_count=token_count,
        page_start=_to_int(page_start, "page start") if page_start is not None else None,
        page_end=_to_int(page_end, "page end") if page_end is not None else None,
        section=section if isinstance(section, str) else None,
        score=round(score, 4),
        content_hash=content_hash,
    )


def assemble_context(
    chunks: list[RetrievedChunk], *, max_tokens: int
) -> tuple[list[RetrievedChunk], str, int]:
    """Assign S1..Sn in rank order and fit blocks into the token budget."""
    selected: list[RetrievedChunk] = []
    blocks: list[str] = []
    used = 0
    for rank, chunk in enumerate(chunks, start=1):
        location = f" p.{chunk.page_start}-{chunk.page_end}" if chunk.page_start is not None else ""
        section = f" [{chunk.section}]" if chunk.section else ""
        block = f"[S{rank}] {chunk.document_name}{location}{section}\n{chunk.content}"
        tokens = estimate_tokens(block)
        if tokens > max_tokens or (used + tokens > max_tokens and selected):
            continue
        selected.append(
            RetrievedChunk(
                citation_id=f"S{rank}",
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
        )
        blocks.append(block)
        used += tokens
    return selected, "\n\n".join(blocks), used


class RetrievalService:
    def __init__(
        self,
        *,
        database: Database,
        embeddings: EmbeddingService,
        repository: RetrievalRepository,
        settings: Settings,
    ) -> None:
        self._database = database
        self._embeddings = embeddings
        self._repository = repository
        self._settings = settings

    async def retrieve(
        self,
        auth: AuthContext,
        *,
        question: str,
        document_ids: list[uuid.UUID] | None = None,
    ) -> RetrievalResult:
        clean_question = question.strip()
        if not clean_question:
            raise AppError("validation_error", "The request is invalid.", status_code=422)
        if len(clean_question) > self._settings.max_question_chars:
            raise AppError("question_too_long", "The question is too long.", status_code=422)
        if document_ids is not None and len(document_ids) > self._settings.max_document_filter_ids:
            raise AppError("validation_error", "The request is invalid.", status_code=422)

        try:
            vector = await self._embeddings.encode_query(clean_question)
        except EmbeddingUnavailableError as exc:
            raise AppError(
                "embedding_unavailable",
                "The embedding service is temporarily unavailable.",
                status_code=503,
            ) from exc

        async with self._database.transaction() as connection:
            await set_request_claims(connection, auth, issuer=self._settings.jwt_issuer)
            rows = await self._repository.search(
                connection,
                user_id=auth.user_id,
                embedding=vector,
                document_ids=document_ids,
                top_k=self._settings.retrieval_top_k,
                min_similarity=self._settings.retrieval_min_similarity,
                ef_search=self._settings.hnsw_ef_search,
            )

        valid: list[RetrievedChunk] = []
        seen: set[tuple[uuid.UUID, int]] = set()
        for row in rows:
            try:
                chunk = validate_row(row)
            except InvalidCitationError as exc:
                logger.warning(
                    "retrieval_citation_rejected",
                    extra={"event": "retrieval_citation_rejected", "reason": str(exc)},
                )
                continue
            key = (chunk.document_id, chunk.chunk_index)
            if key in seen:
                continue
            seen.add(key)
            valid.append(chunk)
        valid.sort(key=lambda chunk: (-chunk.score, str(chunk.chunk_id), chunk.chunk_index))

        selected, context, used = assemble_context(
            valid, max_tokens=self._settings.context_max_tokens
        )
        return RetrievalResult(
            question=clean_question,
            chunks=tuple(selected),
            context=context,
            context_tokens=used,
            chunks_found=len(rows),
            top_k=self._settings.retrieval_top_k,
            min_similarity=self._settings.retrieval_min_similarity,
            insufficient_evidence=not bool(valid) or used < 40,
        )
