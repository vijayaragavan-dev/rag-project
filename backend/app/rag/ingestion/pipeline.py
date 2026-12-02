"""End-to-end document processing: validate -> extract -> clean -> chunk."""

from __future__ import annotations

from app.core.config import Settings
from app.rag.chunking.chunker import chunk_document
from app.rag.ingestion.cleaning import clean_document
from app.rag.ingestion.extractors import extract_docx, extract_pdf, extract_txt
from app.rag.ingestion.models import ProcessedDocument
from app.rag.ingestion.validation import validate_upload_bytes

_EXTRACTORS = {
    "pdf": extract_pdf,
    "docx": extract_docx,
    "txt": extract_txt,
}


def process_document(
    *,
    content: bytes,
    filename: str,
    mime_type: str,
    settings: Settings,
) -> ProcessedDocument:
    """Pure, deterministic stage chain. External I/O stays at the edges."""
    extension = validate_upload_bytes(
        content=content, filename=filename, mime_type=mime_type, settings=settings
    )
    extracted = _EXTRACTORS[extension](content, settings=settings)
    cleaned = clean_document(extracted, max_chars=settings.max_extracted_chars)
    chunks = chunk_document(cleaned, settings=settings)
    return ProcessedDocument(
        chunks=tuple(chunks), page_count=cleaned.page_count, extension=extension
    )
