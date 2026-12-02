---
name: Document Processing
description: "Use when implementing or debugging PDF, DOCX, and TXT upload validation, text extraction, cleaning, chunking, page/section metadata, or ingestion failure handling."
---

# Document Processing

## Purpose

Turn untrusted uploaded files into clean, citation-ready chunks without losing page or section information. Processing must be bounded, deterministic where possible, and explicit about unsupported or malformed documents.

## When to use

- Adding or changing PDF, DOCX, or TXT support.
- Investigating empty extraction, missing pages, broken tables, mojibake, or bad chunk boundaries.
- Changing chunk size, overlap, metadata, or ingestion status behavior.
- Reviewing upload validation or file-processing security.
- Building fixtures for ingestion tests.

## Required workflow

1. **Validate before parsing.** Check extension, declared MIME type, magic bytes, size, page count, encryption, and compression bounds. Reject unsupported input with a typed error.
2. **Extract with structure.** Preserve page numbers for PDF, paragraph/heading/table order for DOCX, and encoding information for TXT. Do not flatten everything into one anonymous string.
3. **Clean conservatively.** Normalize Unicode and whitespace, remove control characters, and fix hyphenation only when the pattern is clear. Do not destroy headings, punctuation, or table structure.
4. **Chunk with token awareness.** Use the embedding model's tokenizer or a compatible tokenizer. Target 200-250 tokens, overlap 40-50, and never exceed 256 tokens for `all-MiniLM-L6-v2`.
5. **Attach metadata.** Every chunk gets `document_id`, `chunk_index`, `page_start`, `page_end`, `section`, `token_count`, and `content_hash`.
6. **Persist the original and the result.** Store the original file under a UUID path in Supabase Storage; store the path, size, MIME type, page count, status, and error in the database.
7. **Test with real fixtures.** Cover normal, empty, encrypted, scanned, malformed, multi-page, table-heavy, and Unicode documents.

## Recommended implementation practices

### PDF with PyMuPDF

- Open with a context manager and check `doc.is_encrypted` / `doc.needs_pass` before extracting.
- Enforce a page limit (`MAX_PDF_PAGES`) before iterating.
- Extract page by page so page numbers are preserved:

```python
import fitz  # PyMuPDF

pages = []
with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
    if doc.is_encrypted or doc.needs_pass:
        raise UnsupportedDocument("Encrypted PDFs are not supported.")
    if doc.page_count > max_pages:
        raise DocumentTooLarge("PDF exceeds the page limit.")
    for page_number, page in enumerate(doc, start=1):
        text = page.get_text("text", sort=True).strip()
        pages.append({"page": page_number, "text": text})
```

- `sort=True` helps with multi-column layouts, but verify against real documents. Do not assume reading order is perfect.
- An empty page is not automatically a scanned page. Count empty pages and reject the document if most pages are empty and no text layer exists. OCR is out of scope initially.
- Do not use `extract_text()` if you need page-level citations; it loses page boundaries.

### DOCX with python-docx

- Iterate the document body in order so paragraphs and tables do not get separated:

```python
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

doc = Document(docx_bytes)
for child in doc.element.body.iterchildren():
    if child.tag.endswith("}p"):
        paragraph = Paragraph(child, doc)
        # capture paragraph.style.name for headings, paragraph.text for content
    elif child.tag.endswith("}tbl"):
        table = Table(child, doc)
        # render rows as pipe-separated text, preserving cell order
```

- Preserve heading styles as section markers. Do not treat every bold paragraph as a heading.
- Render tables as readable text, for example `cell 1 | cell 2 | cell 3` per row. Keep the table near its surrounding paragraphs.
- DOCX is a ZIP container. Enforce a maximum uncompressed size and reject suspicious compression ratios before parsing.

### TXT

- Try `utf-8-sig` first, then `utf-16`, then a documented fallback such as `cp1252` or `latin-1`.
- Reject the file if the decoded text has a high replacement-character ratio or contains binary control bytes.
- Normalize `\r\n` and `\r` to `\n`.
- Do not silently accept mojibake. Record the encoding used.

### Cleaning rules

- Apply Unicode NFKC normalization.
- Remove null bytes and most control characters except `\n` and `\t`.
- Collapse runs of spaces and blank lines, but keep paragraph breaks.
- Fix hyphenated line breaks only when the pattern is a word split, not a real hyphenated compound.
- Remove repeated headers/footers only after detecting a consistent pattern across pages. When in doubt, keep the text; over-cleaning loses evidence.
- Keep a mapping from cleaned text back to page numbers and section headings.

### Chunking rules

- Use the embedding model's tokenizer or a tokenizer with the same tokenization behavior. Do not approximate with characters.
- Target 200-250 tokens, overlap 40-50, hard maximum 256.
- Prefer paragraph and section boundaries. Split long paragraphs at sentence boundaries before falling back to token windows.
- Do not create chunks that cross document boundaries.
- Drop whitespace-only chunks. Merge tiny tails below a minimum length (for example, 20 tokens) into the previous chunk.
- Assign `chunk_index` sequentially per document. Compute a SHA-256 hash of the normalized chunk text for deduplication.
- Keep enough context at the start of each chunk to be understandable, but do not prepend the entire document title to every chunk unless it improves retrieval measurably.

## Common mistakes to avoid

- Trusting the filename extension without checking magic bytes.
- Reading the whole upload into memory before enforcing a size limit.
- Using `extract_text()` and losing page numbers.
- Treating a scanned PDF as an empty document without an explicit error.
- Splitting DOCX paragraphs and tables into separate passes and losing order.
- Aggressive regex cleaning that removes headings, punctuation, or table content.
- Chunking by character count instead of tokens.
- Chunking above the model's 256-token limit.
- Reusing `chunk_index` across documents or leaving gaps that break citation lookup.
- Storing the file blob in Postgres instead of Supabase Storage.
- Using the user-supplied filename as a storage path.

## Security considerations

- Validate extension, MIME type, magic bytes, and size. The extension alone is not evidence.
- Bound decompression for DOCX (ZIP) and parsing work for PDF. Reject suspicious compression ratios and oversized page counts.
- Treat PDF and DOCX parsers as attack surface. Keep PyMuPDF and python-docx patched; consider processing in a restricted worker/container in production.
- Generate a UUID storage path and sanitize the display filename. Prevent path traversal.
- Store files in a private bucket with user-scoped access and short-lived signed URLs.
- Do not log document text, extracted PII, or file contents.
- If malware scanning is not implemented, document it as a residual risk and keep uploads limited to trusted users until it is.

## Testing and verification

Create fixtures for:

- A normal multi-page PDF with headings and a table.
- A PDF with an empty page and a scanned page.
- An encrypted PDF.
- A malformed/truncated PDF.
- A DOCX with paragraphs, headings, and tables in mixed order.
- A DOCX with a suspicious compression ratio (zip bomb guard).
- UTF-8, UTF-16, and Windows-1252 TXT files.
- A file with mixed line endings and Unicode punctuation.
- An empty file and a file above the size/page limit.

Assertions:

- Page numbers and section markers survive extraction.
- No chunk exceeds 256 tokens.
- Chunk text is non-empty and content hashes are stable.
- Re-processing the same document produces the same chunk count and hashes.
- Unsupported files fail with a typed error and a user-safe message.
- The original file path is a UUID, not the user filename.

Run the tests with `uv run pytest` and report the exact fixtures and results. Do not download an embedding model in unit tests; use a fake tokenizer/encoder where needed.

## Integration with other components

- **embedding-generation** consumes chunks; chunk size must respect the model's token limit.
- **vector-database** stores chunk metadata and vectors; do not drop fields needed for citations.
- **fastapi-development** owns upload validation, storage, status transitions, and error mapping.
- **react-development** displays upload progress, status, and processing errors.
- **testing-and-security** reviews upload abuse cases and fixture coverage.
