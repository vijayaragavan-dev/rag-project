"""Conservative text normalization. Meaningful structure is preserved."""

from __future__ import annotations

import unicodedata

from app.rag.ingestion.models import ExtractedDocument

_CONTROL_EXCEPT_LAYOUT = {char for char in range(32) if char not in (9, 10)}


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(char for char in text if ord(char) not in _CONTROL_EXCEPT_LAYOUT)
    lines = [line.rstrip() for line in text.split("\n")]
    result: list[str] = []
    blank_run = 0
    for line in lines:
        if line:
            blank_run = 0
            result.append(line)
        else:
            blank_run += 1
            if blank_run <= 2:
                result.append("")
    return "\n".join(result).strip()


def clean_document(document: ExtractedDocument, *, max_chars: int) -> ExtractedDocument:
    blocks = tuple(
        block.__class__(
            text=normalized,
            page_start=block.page_start,
            page_end=block.page_end,
            section=block.section,
        )
        for block in document.blocks
        if (normalized := normalize_text(block.text))
    )
    if not blocks:
        from app.rag.ingestion.errors import document_no_text

        raise document_no_text()
    total = sum(len(block.text) for block in blocks)
    if total > max_chars:
        from app.rag.ingestion.errors import extracted_text_too_large

        raise extracted_text_too_large(max_chars)
    return ExtractedDocument(
        blocks=blocks, page_count=document.page_count, extension=document.extension
    )
