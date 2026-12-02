"""Citation parsing and validation against the Task 9 retrieval result."""

from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

from app.rag.generation.errors import InvalidCitationError
from app.rag.retrieval.service import RetrievedChunk

CITATION_PATTERN = re.compile(r"\[S(\d+)\]")
MAX_ANSWER_CHARS = 8000


@dataclass(frozen=True, slots=True)
class VerifiedCitation:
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
    source_available: bool = True


def validate_answer(
    answer: str,
    valid: dict[str, RetrievedChunk],
    *,
    max_snippet_chars: int = 500,
) -> list[VerifiedCitation]:
    """Return only citations that map to supplied chunks, in label order."""
    if not isinstance(answer, str) or not answer.strip():
        raise InvalidCitationError("The answer was empty.")
    if len(answer) > MAX_ANSWER_CHARS:
        raise InvalidCitationError("The answer was too long.")

    found = CITATION_PATTERN.findall(answer)
    if not found:
        raise InvalidCitationError("The answer contained no citations.")
    cited: list[str] = []
    for number in found:
        label = f"S{int(number)}"
        if label not in valid:
            raise InvalidCitationError(f"Unknown citation label: {label}")
        if label not in cited:
            cited.append(label)

    result: list[VerifiedCitation] = []
    for label in sorted(cited, key=lambda value: int(value[1:])):
        chunk = valid[label]
        snippet = chunk.content[:max_snippet_chars]
        result.append(
            VerifiedCitation(
                citation_id=label,
                document_id=chunk.document_id,
                chunk_id=chunk.chunk_id,
                document_name=chunk.document_name,
                chunk_index=chunk.chunk_index,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section=chunk.section,
                snippet=snippet,
                score=chunk.score,
                content_hash=chunk.content_hash,
            )
        )
    return result
