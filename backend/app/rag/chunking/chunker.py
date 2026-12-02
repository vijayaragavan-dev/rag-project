"""Deterministic, bounded, metadata-preserving chunking.

Token counts use a documented four-characters-per-token approximation for
English text. This is conservative for the MiniLM WordPiece tokenizer, whose
256-token cap is the real hard limit; Task 8 validates final counts with the
model tokenizer. Character windows never mix blocks, so page and section
metadata remain exact.
"""

from __future__ import annotations

import math
import re

from app.core.config import Settings
from app.rag.ingestion.errors import chunk_exceeds_hard_cap, too_many_chunks
from app.rag.ingestion.models import Chunk, ExtractedDocument, TextBlock

CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def _pieces(text: str, max_chars: int) -> list[str]:
    """Split text into paragraph/word pieces no larger than ``max_chars``."""
    pieces: list[str] = []
    for paragraph in re.split(r"\n\s*\n|\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        while len(paragraph) > max_chars:
            cut = paragraph.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            pieces.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if paragraph:
            pieces.append(paragraph)
    return pieces


def _overlap_tail(text: str, overlap_chars: int) -> str:
    if overlap_chars <= 0 or len(text) <= overlap_chars:
        return ""
    tail = text[-overlap_chars:]
    boundary = tail.find(" ")
    return tail[boundary + 1 :].strip() if 0 <= boundary < len(tail) else tail.strip()


def _chunk_block(
    block: TextBlock, *, size_chars: int, overlap_chars: int, hard_cap_chars: int
) -> list[Chunk]:
    chunks: list[Chunk] = []
    current = ""
    index = 0
    for piece in _pieces(block.text, size_chars):
        candidate = f"{current}\n{piece}".strip() if current else piece
        if len(candidate) > size_chars:
            if estimate_tokens(current) > hard_cap_chars // CHARS_PER_TOKEN:
                raise chunk_exceeds_hard_cap()
            chunks.append(
                Chunk(
                    chunk_index=index,
                    content=current,
                    token_count=estimate_tokens(current),
                    page_start=block.page_start,
                    page_end=block.page_end,
                    section=block.section,
                )
            )
            index += 1
            current = f"{_overlap_tail(current, overlap_chars)}\n{piece}".strip()
            if len(current) > size_chars:
                current = piece
        else:
            current = candidate
    if current:
        chunks.append(
            Chunk(
                chunk_index=index,
                content=current,
                token_count=estimate_tokens(current),
                page_start=block.page_start,
                page_end=block.page_end,
                section=block.section,
            )
        )
    return chunks


def chunk_document(document: ExtractedDocument, *, settings: Settings) -> list[Chunk]:
    size_chars = settings.chunk_size_tokens * CHARS_PER_TOKEN
    overlap_chars = settings.chunk_overlap_tokens * CHARS_PER_TOKEN
    hard_cap_chars = settings.chunk_hard_cap_tokens * CHARS_PER_TOKEN

    result: list[Chunk] = []
    seen: set[str] = set()
    next_index = 0
    for block in document.blocks:
        for chunk in _chunk_block(
            block,
            size_chars=size_chars,
            overlap_chars=overlap_chars,
            hard_cap_chars=hard_cap_chars,
        ):
            if not chunk.content or chunk.content in seen:
                continue
            if chunk.token_count > settings.chunk_hard_cap_tokens:
                raise chunk_exceeds_hard_cap()
            seen.add(chunk.content)
            result.append(
                Chunk(
                    chunk_index=next_index,
                    content=chunk.content,
                    token_count=chunk.token_count,
                    page_start=chunk.page_start,
                    page_end=chunk.page_end,
                    section=chunk.section,
                )
            )
            next_index += 1
            if len(result) > settings.max_chunks_per_document:
                raise too_many_chunks(settings.max_chunks_per_document)
    if not result:
        from app.rag.ingestion.errors import document_no_text

        raise document_no_text()
    return result
