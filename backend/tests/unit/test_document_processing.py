"""Task 7 processing tests with deterministic local fixtures."""

from __future__ import annotations

import io
import zipfile

import pymupdf
import pytest
from docx import Document as DocxDocument

from app.core.config import Settings
from app.rag.chunking.chunker import chunk_document, estimate_tokens
from app.rag.ingestion.cleaning import normalize_text
from app.rag.ingestion.errors import ProcessingError
from app.rag.ingestion.extractors import extract_docx, extract_pdf, extract_txt
from app.rag.ingestion.pipeline import process_document
from app.rag.ingestion.validation import validate_upload_bytes


def settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, app_env="test", **overrides)


def make_pdf(pages: list[str], *, encrypted: bool = False) -> bytes:
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        if text:
            page.insert_textbox(pymupdf.Rect(40, 40, 552, 760), text, fontsize=10)
    if encrypted:
        return document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u")
    data = document.tobytes()
    document.close()
    return data


def make_docx(*, with_table: bool = False) -> bytes:
    document = DocxDocument()
    document.add_heading("Policy", level=1)
    for number in range(5):
        document.add_paragraph(f"Paragraph {number} contains stable policy text.")
    if with_table:
        table = document.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Topic"
        table.cell(0, 1).text = "Value"
        table.cell(1, 0).text = "Retention"
        table.cell(1, 1).text = "7 years"
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def test_pdf_pages_and_metadata() -> None:
    result = extract_pdf(make_pdf(["alpha page one", "beta page two"]), settings=settings())

    assert result.page_count == 2
    assert [block.page_start for block in result.blocks] == [1, 2]
    assert all(block.page_start == block.page_end for block in result.blocks)
    assert "alpha" in result.blocks[0].text


def test_pdf_encrypted_and_scanned_are_typed_failures() -> None:
    with pytest.raises(ProcessingError) as encrypted:
        extract_pdf(make_pdf(["secret"], encrypted=True), settings=settings())
    assert encrypted.value.code == "malformed_document"

    with pytest.raises(ProcessingError) as scanned:
        extract_pdf(make_pdf(["", ""]), settings=settings())
    assert scanned.value.code == "scanned_document"


def test_pdf_page_limit() -> None:
    with pytest.raises(ProcessingError) as excinfo:
        extract_pdf(make_pdf(["x"] * 4), settings=settings(max_pdf_pages=3))
    assert excinfo.value.code == "document_too_many_pages"


def test_docx_headings_and_tables() -> None:
    result = extract_docx(make_docx(with_table=True), settings=settings())

    assert result.page_count is None
    assert any(block.section == "Heading 1" for block in result.blocks)
    assert any("7 years" in block.text for block in result.blocks)


def test_docx_macro_entry_is_rejected() -> None:
    source = make_docx()
    stream = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(source)) as original,
        zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as output,
    ):
        for info in original.infolist():
            output.writestr(info, original.read(info.filename))
        output.writestr("word/vbaProject.bin", b"macro")
    with pytest.raises(ProcessingError) as excinfo:
        validate_upload_bytes(
            content=stream.getvalue(),
            filename="macro.docx",
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            settings=settings(),
        )
    assert excinfo.value.code == "macro_enabled_document"


def test_txt_unicode_and_empty() -> None:
    result = extract_txt("héllo\n\nwörld".encode(), settings=settings())
    assert "héllo" in result.blocks[0].text

    with pytest.raises(ProcessingError) as excinfo:
        extract_txt(b"", settings=settings())
    assert excinfo.value.code == "document_no_text"

    with pytest.raises(ProcessingError) as excinfo:
        extract_txt(b"\xff\xfe\x00", settings=settings())
    assert excinfo.value.code == "document_text_encoding_unsupported"


def test_txt_binary_is_rejected() -> None:
    with pytest.raises(ProcessingError) as excinfo:
        validate_upload_bytes(
            content=b"%PDF-1.7 not text",
            filename="fake.txt",
            mime_type="text/plain",
            settings=settings(),
        )
    assert excinfo.value.code == "malformed_document"


def test_normalization_is_conservative() -> None:
    raw = "a  b\r\n\r\n\r\n\r\n    code   \n\ttab"
    result = normalize_text(raw)
    assert "a  b" in result
    assert "\t" in result
    assert "\r" not in result


def test_chunking_is_deterministic_and_preserves_pages() -> None:
    pdf = extract_pdf(make_pdf(["alpha " * 200, "beta " * 200]), settings=settings())
    first = chunk_document(pdf, settings=settings(chunk_size_tokens=60, chunk_overlap_tokens=10))
    second = chunk_document(pdf, settings=settings(chunk_size_tokens=60, chunk_overlap_tokens=10))

    assert first == second
    assert len(first) > 2
    assert {chunk.page_start for chunk in first} == {1, 2}
    assert [chunk.chunk_index for chunk in first] == list(range(len(first)))
    assert all(chunk.token_count <= 256 for chunk in first)
    assert all(chunk.content.strip() for chunk in first)


def test_chunk_overlap_and_no_duplicate_chunks() -> None:
    text = " ".join(f"word{n}" for n in range(400))
    pdf = extract_pdf(make_pdf([text]), settings=settings())
    chunks = chunk_document(pdf, settings=settings(chunk_size_tokens=80, chunk_overlap_tokens=20))

    assert len({chunk.content for chunk in chunks}) == len(chunks)
    assert len(chunks) > 1


def test_pipeline_end_to_end_and_limits() -> None:
    processed = process_document(
        content=make_pdf(["first page text", "second page text"]),
        filename="policy.pdf",
        mime_type="application/pdf",
        settings=settings(),
    )
    assert processed.extension == "pdf"
    assert processed.page_count == 2
    assert processed.chunks

    with pytest.raises(ProcessingError) as excinfo:
        process_document(
            content=make_pdf(["x " * 600]),
            filename="policy.pdf",
            mime_type="application/pdf",
            settings=settings(max_pdf_pages=2, max_extracted_chars=1000),
        )
    assert excinfo.value.code == "document_extracted_text_too_large"


def test_token_estimate_is_bounded() -> None:
    assert estimate_tokens("") == 1
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2
