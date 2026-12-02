"""Format-specific extraction. Each extractor is bounded and deterministic."""

from __future__ import annotations

import io
import zipfile

import pymupdf
from docx import Document

from app.core.config import Settings
from app.rag.ingestion.errors import (
    document_no_text,
    malformed_document,
    scanned_document,
    too_many_pages,
    unsupported_encoding,
)
from app.rag.ingestion.models import ExtractedDocument, TextBlock


def extract_pdf(content: bytes, *, settings: Settings) -> ExtractedDocument:
    try:
        with pymupdf.open(  # type: ignore[no-untyped-call]
            stream=content, filetype="pdf"
        ) as pdf:
            if pdf.is_encrypted or pdf.needs_pass:
                raise malformed_document("The PDF is encrypted.")
            if pdf.page_count < 1:
                raise document_no_text()
            if pdf.page_count > settings.max_pdf_pages:
                raise too_many_pages(settings.max_pdf_pages)
            page_count = pdf.page_count
            blocks: list[TextBlock] = []
            for number in range(page_count):
                text = pdf[number].get_text("text")
                if text and text.strip():
                    blocks.append(
                        TextBlock(
                            text=text,
                            page_start=number + 1,
                            page_end=number + 1,
                            section=None,
                        )
                    )
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise malformed_document("The PDF could not be parsed.") from exc
    if not blocks:
        raise scanned_document()
    return ExtractedDocument(blocks=tuple(blocks), page_count=page_count, extension="pdf")


def extract_docx(content: bytes, *, settings: Settings) -> ExtractedDocument:
    del settings  # bounds are checked in validation.py
    try:
        with zipfile.ZipFile(io.BytesIO(content)):
            document = Document(io.BytesIO(content))
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise malformed_document("The DOCX could not be parsed.") from exc

    blocks: list[TextBlock] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style_name = paragraph.style.name if paragraph.style is not None else ""
        section = style_name if style_name.startswith("Heading") else None
        blocks.append(TextBlock(text=text, page_start=None, page_end=None, section=section))
    for table in document.tables:
        rows = [" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows]
        text = "\n".join(row for row in rows if row.strip())
        if text:
            blocks.append(TextBlock(text=text, page_start=None, page_end=None, section=None))
    if not blocks:
        raise document_no_text()
    return ExtractedDocument(blocks=tuple(blocks), page_count=None, extension="docx")


def extract_txt(content: bytes, *, settings: Settings) -> ExtractedDocument:
    del settings
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as utf8_exc:
        if content.startswith(b"\xff\xfe") or content.startswith(b"\xfe\xff"):
            try:
                text = content.decode("utf-16")
            except UnicodeDecodeError as exc:
                raise unsupported_encoding() from exc
        else:
            raise unsupported_encoding() from utf8_exc
    if not text.strip():
        raise document_no_text()
    blocks: list[TextBlock] = []
    for paragraph in text.replace("\r\n", "\n").replace("\r", "\n").split("\n\n"):
        cleaned = paragraph.strip()
        if cleaned:
            blocks.append(TextBlock(text=cleaned, page_start=None, page_end=None, section=None))
    if not blocks:
        raise document_no_text()
    return ExtractedDocument(blocks=tuple(blocks), page_count=None, extension="txt")
