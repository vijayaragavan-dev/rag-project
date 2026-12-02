"""Immutable stage outputs for the ingestion pipeline."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TextBlock:
    text: str
    page_start: int | None
    page_end: int | None
    section: str | None


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    blocks: tuple[TextBlock, ...]
    page_count: int | None
    extension: str

    @property
    def total_chars(self) -> int:
        return sum(len(block.text) for block in self.blocks)


@dataclass(frozen=True, slots=True)
class Chunk:
    chunk_index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    section: str | None


@dataclass(frozen=True, slots=True)
class ProcessedDocument:
    chunks: tuple[Chunk, ...]
    page_count: int | None
    extension: str
