# Document Processing Contract — Enterprise AI Knowledge Assistant

**Status: Proposed design — not implemented or tested.**

- **Date:** 2026-11-28
- **Owner:** `rag-specialist`, reviewed by `rag-architect`
- **Authority:** `architecture-decisions.md` D7, D8. If this document conflicts with the register, the register wins.
- **Scope:** upload validation, PDF/DOCX/TXT extraction, cleaning, chunking, limits, parser isolation, metadata, error codes, and fixtures for v1.
- **Companion:** `rag-pipeline.md` owns embedding, retrieval, generation, and the ingestion state machine. `api-contracts.md` owns the HTTP upload surface.
- **Evidence:** no file has been parsed, no parser subprocess has run, no chunk has been produced, and no fixture has been executed. Everything below is **Proposed**.

## 1. Processing model

Document processing has two phases:

1. **Upload validation** (request path): cheap, bounded checks that decide whether the bytes are an acceptable PDF/DOCX/TXT and whether this user already uploaded the same bytes. It does not fully parse the document.
2. **Ingestion** (worker): deep structural checks, extraction, cleaning, chunking, and embedding. A file that passes upload can still fail ingestion; the document then has `status="failed"` and a typed `errorCode`.

This split is deliberate. Upload stays responsive and bounded by bytes; expensive or parser-dependent checks happen in the isolated worker. The frontend must poll the document status and render ingestion failures, not assume a 201 means success.

## 2. Validation order

### 2.1 Upload

1. **Filename:** non-empty after sanitization; at most 255 characters; final suffix in `.pdf`, `.docx`, `.txt` (case-insensitive); no path separators, control characters, or leading/trailing whitespace. The display name is sanitized with Unicode NFC and stripped of path components. It is never used as a storage path.
2. **Declared MIME:** must equal the canonical MIME for the extension. PDF `application/pdf`; DOCX `application/vnd.openxmlformats-officedocument.wordprocessingml.document`; TXT `text/plain`. `application/octet-stream` is rejected in v1.
3. **Size:** `0 < size_bytes <= 20 * 1024 * 1024` (20 MiB), enforced while streaming. Never read the file unbounded into memory. A `Content-Length` fast check may reject earlier, but the byte cap is authoritative.
4. **Magic/container signature:** PDF `%PDF-` within the first 1024 bytes; DOCX a ZIP with `PK\x03\x04` and required entries (`[Content_Types].xml`, `word/document.xml`); TXT no known binary signature and no NUL in the first 8 KiB. A wrong or missing signature, or a DOCX missing a required entry, is `415 unsupported_media_type`. A file with a valid signature whose ZIP container cannot be opened is `422 malformed_document`.
5. **SHA-256** of the raw bytes; duplicate lookup on `(user_id, content_hash)` among non-`deleting` documents.
6. **Post-accept:** store the private object and insert a `pending` row.

### 2.2 Ingestion

7. PDF encryption, page count, malformed structure, text layer/scanned detection.
8. DOCX archive bounds, macro presence, decode.
9. TXT decoding and replacement-character ratio.
10. Extraction and raw character cap.
11. Cleaning and cleaned character cap.
12. Chunking, chunk cap, and the 256-encoded-token hard cap.
13. Embedding and the fenced index commit.

A failure at any ingestion step sets `status="failed"`, a safe `errorCode`, and a fixed `errorMessage`. No partial chunks are committed.

## 3. Per-format behavior

| | PDF | DOCX | TXT |
| --- | --- | --- | --- |
| Signature | `%PDF-` within first 1024 bytes. | ZIP `PK\x03\x04`; `[Content_Types].xml` and `word/document.xml` present. | No magic; reject known binary signatures and NUL in the first 8 KiB. |
| Parser | PyMuPDF page-by-page, `get_text("text", sort=True)`. | `python-docx`; iterate `doc.element.body.iterchildren()` in order. | Standard-library decode. |
| Page numbers | 1-based, preserved. | `NULL` (no pagination model). | `NULL`. |
| Sections | Optional `doc.get_toc(simple=True)` map; otherwise `NULL`. | `Heading 1..6`/`Title` → `section`, `heading_level`; `metadata.section_path`. | `NULL` in v1; no invented convention. |
| Tables | Text only; no structural table extraction. | Each row → `table_row` block, cells joined `" | "`; first row `is_header_row`; order preserved. | None. |
| Reject | Encrypted/password, malformed, 0 pages, >300 pages, no text layer, scanned. | Macro-enabled, zip bomb, >100 MiB uncompressed, ratio >100, malformed. | Binary, NUL, undecodable, replacement ratio >1%. |
| Warnings | Empty page, repaired PDF, TOC absent. | Merged cells, skipped empty paragraphs. | Encoding used. |

### 3.1 PDF

- **Extraction:** iterate pages in order, extract text with `sort=True`, and emit blocks per page. Preserve 1-based page numbers. Empty pages produce a warning, not a failure, unless the whole document is empty.
- **Encryption:** a password-protected or encrypted PDF is `encrypted_document`. There is no password prompt or empty-password attempt that bypasses encryption.
- **Page count:** zero pages is `malformed_document`; more than `MAX_PDF_PAGES=300` is `document_too_many_pages`.
- **Scanned detection:** reject as `scanned_document` when `total_chars < 100`, or when `empty_pages / page_count >= 0.90` and `total_chars / page_count < 20` with images present on at least 90% of pages. If there is no text and no images, use `document_no_text`. Individual empty pages are warnings only. There is no OCR in v1.
- **Sections:** use the PDF outline (`get_toc(simple=True)`) to map page numbers to the active heading. If the outline is absent or inconsistent, `section` is `NULL`; do not invent headings from font size.
- **Tables:** text is extracted in reading order; table structure is not reconstructed. A table may appear as consecutive lines. This is a known limitation, not a silent guarantee.
- **Malformed files:** a parser exception or a structure that PyMuPDF cannot repair is `malformed_document`. Parser output is never included in the error message.

### 3.2 DOCX

- **Archive guard:** before parsing, inspect the ZIP central directory. Reject when the sum of `ZipInfo.file_size` exceeds `MAX_DOCX_UNCOMPRESSED_MB=100` (`document_docx_uncompressed_too_large`), when `uncompressed / max(compressed, 1) > 100` (`document_docx_compression_ratio_exceeded`), when there are more than `MAX_DOCX_ENTRIES=10,000` entries (`malformed_document`), when an entry path is absolute or contains `..` (`malformed_document`), or when `word/vbaProject.bin` exists (`macro_enabled_document`). A standard encrypted DOCX is an OLE compound file, not a ZIP; it fails the upload signature check with `415 unsupported_media_type` before this guard runs.
- **Body order:** iterate `doc.element.body.iterchildren()` so paragraphs and tables keep document order. Do not rely on `doc.paragraphs` plus `doc.tables`, which loses interleaving.
- **Headings:** `Heading 1..6` and `Title` become `section` values and set `heading_level`. The active heading is tracked in `metadata.section_path`. A heading starts a new chunk in the chunker.
- **Tables:** each row becomes a `table_row` block; cells are joined with `" | "`. The first row is marked `is_header_row=true`. Merged cells may repeat text; this is a warning, not a failure. When a table is split across chunks, the header row is repeated.
- **Not extracted in v1:** footnotes, endnotes, text boxes, shapes, tracked changes, comments, and headers/footers. A document that relies on those for meaning may lose content; this is a documented limitation.
- **Pages:** DOCX has no reliable pagination in `python-docx`; `page_start`/`page_end` are `NULL` and `page_count` is `NULL`. Citations use sections.
- **Macros:** any `vbaProject.bin` is rejected as `macro_enabled_document`; `.docm` renamed to `.docx` fails the archive guard with the same code.

### 3.3 TXT

- **Binary sniff at upload:** reject known binary signatures (PDF, ZIP, PNG, JPEG, GIF, ELF, PE `MZ`, gzip, OLE) and NUL bytes in the first 8 KiB with `415 unsupported_media_type`. This is the deterministic upload-time outcome for those inputs.
- **Decode order at ingestion:** BOM detection (UTF-8, UTF-16 LE/BE) → strict UTF-8 → UTF-16 only if the NUL pattern indicates it → strict `cp1252`. Reject UTF-32 BOM. If decoding still fails, or a NUL appears beyond the upload sniff window, `document_text_encoding_unsupported`.
- **Replacement ratio:** if more than 1% of decoded characters are U+FFFD, reject as `document_text_encoding_unsupported` rather than storing mojibake.
- **Normalization:** `\r\n` and `\r` → `\n`. Record `metadata.encoding`.
- **Pages/sections:** both null. There is no heading convention for plain text in v1; do not infer one.

## 4. Cleaning rules

Cleaning is deterministic and format-independent after extraction.

1. Apply Unicode NFKC.
2. Remove `\x00`.
3. Remove C0/C1 control characters except `\n` and `\t`.
4. Remove zero-width space (`\u200b`) and BOM (`\ufeff`).
5. Normalize line endings to `\n`.
6. Collapse runs of two or more spaces/tabs to one space.
7. Strip leading/trailing whitespace per line.
8. Collapse three or more newlines to two.
9. Dehyphenate only `(?<=[A-Za-z])-\n(?=[a-z])` when the preceding word is at least 3 characters; count the joins.
10. Preserve block order, page numbers, sections, headings, punctuation, and table separators.
11. Do **not** remove repeated headers/footers in v1. Detect and warn `repeated_header_footer_retained` with page numbers, without logging the text.
12. Recompute the cleaned character count; above `MAX_EXTRACTED_CHARS=1,000,000` is `document_extracted_text_too_large`.

`cleaning_stats` records null bytes removed, control characters removed, whitespace runs collapsed, and hyphenations joined. It never contains document text.

## 5. Chunking contract

### 5.1 Tokenizer and counts

- Use the embedding model's own `BertTokenizerFast` (WordPiece, uncased), loaded from the pinned model revision. Do not approximate with whitespace or character counts.
- `body_token_count` = number of tokens with `add_special_tokens=False`, including overlap text.
- `token_count` = `body_token_count + 2` for `[CLS]` and `[SEP]`; this is the value stored in `document_chunks.token_count`.
- Target `token_count <= 220`; body target `<= 218`.
- Hard cap `token_count <= 256`. Never use `truncation=True`.
- Overlap target 40 body tokens, extended backward to a word boundary, never more than 50.
- Continuation new-content budget = `218 - actual_overlap`; first chunk or section start = 218.
- Minimum body 20 tokens.

### 5.2 Algorithm

1. Walk `CleanedBlock`s in order. Tokenize each block independently with `add_special_tokens=False`.
2. A heading starts a new chunk and is prepended to following content. Never emit a heading alone unless the section has no body.
3. Pack whole blocks up to the budget. Prefer block boundaries, then sentence boundaries (`.?!` followed by whitespace and an uppercase letter, digit, or quote, or a newline), then token windows.
4. A block larger than the budget is split at sentence boundaries. An oversized sentence is split at token windows with the same overlap rule.
5. Keep table rows together where possible. When a table must split, repeat the header row in each part and record `table_ids` in `metadata`.
6. Overlap: prepend the decoded suffix of the previous chunk (last 40 body tokens, extended to a word boundary, ≤50). Skip overlap when the next chunk starts with a heading. Re-tokenize the combined text and assert `token_count <= 256`.
7. Minimum body 20. Merge a tail shorter than 20 into the previous chunk when the merged encoded count is ≤256. If the merge would exceed 256, move tokens from the previous chunk into the tail until both are ≥20 and ≤256. A document shorter than 20 tokens remains one chunk with `metadata.short_document=true`.
8. Drop whitespace-only chunks. Drop exact duplicate chunk texts within the document, keeping the first; record `duplicate_chunks_dropped`.
9. Assign `chunk_index` 0..n-1 after merge/dedupe. `page_start`/`page_end` cover all text in the chunk including overlap. `section` is the heading at the first new-content token, not the overlap. `is_continuation = overlap_token_count > 0`. `block_start_index`/`block_end_index` cover the chunk text.
10. `content_hash = sha256(NFKC(text).strip().encode("utf-8")).hexdigest()`, lowercase 64 hex characters.

### 5.3 Determinism and failure

Same input, tokenizer revision, and configuration must produce identical chunks and hashes. Any final chunk above 256 encoded tokens is `chunk_exceeds_hard_cap`; fail the document. Do not truncate, do not embed a partial chunk, and do not silently drop the tail.

### 5.4 Chunk metadata

Every chunk carries:

- `document_id`, `user_id`, `chunk_index`, `text`, `token_count`, `body_token_count`, `overlap_token_count`, `is_continuation`.
- `page_start`, `page_end`, `section`, `content_hash`.
- `block_start_index`, `block_end_index`.
- `metadata`: sections spanned, table IDs, `short_document`, `duplicate_chunks_dropped`, and any extraction warnings relevant to the chunk.

The database row stores `token_count`, page/section, content hash, model/revision, embedding, and metadata. Internal body/overlap counts live in `metadata` if they are needed for debugging.

## 6. Limits

| Setting | Value | Enforced at |
| --- | --- | --- |
| `MAX_UPLOAD_MB` | 20 | Upload stream. |
| `MAX_PDF_PAGES` | 300 | Ingestion. |
| `MAX_EXTRACTED_CHARS` | 1,000,000 | Ingestion, raw and cleaned. |
| `MAX_CHUNKS_PER_DOCUMENT` | 2,000 | Ingestion. |
| `MAX_INGEST_SECONDS` | 300 | Worker deadline. |
| `MAX_DOCX_UNCOMPRESSED_MB` | 100 | Ingestion archive guard. |
| `MAX_DOCX_COMPRESSION_RATIO` | 100 | Ingestion archive guard. |
| `MAX_DOCX_ENTRIES` | 10,000 | Ingestion archive guard. |
| `PARSER_TIMEOUT_SECONDS` | 120 | Parser subprocess. |
| `PARSER_MAX_STDOUT_MB` | 8 | Parser subprocess. |
| `CHUNK_SIZE_TOKENS` | 220 | Chunker target. |
| `CHUNK_OVERLAP_TOKENS` | 40 | Chunker. |
| Hard chunk cap | 256 | Chunker. |
| Minimum body | 20 | Chunker. |
| `EMBEDDING_BATCH_SIZE` | 32 | Embedder. |
| `MAX_QUESTION_CHARS` | 2,000 | Chat validation. |
| `MAX_QUESTION_TOKENS` | 256 | Chat validation. |

`MAX_INGEST_SECONDS` is an overall worker deadline. The parser timeout is shorter so a hung parser is killed before the overall deadline. A document that exceeds the overall deadline is `ingestion_stalled` with the fixed processing-window message, not a partial success. The 15-minute stale sweep is the crash-recovery backstop for a worker that cannot report its own deadline.

## 7. Parser isolation

v1 runs extraction in a subprocess, not in the API process.

- The parent writes the file bytes to a UUID-named temp file under a private temp directory.
- It spawns `sys.executable -I -m app.rag.ingestion.parser_worker` with a sanitized environment containing only `PATH`, `SYSTEMROOT`, `TEMP`, and `PYTHONIOENCODING`. Because `-I` excludes the current directory from `sys.path`, the backend package must be installed in the environment; otherwise the subprocess cannot import `app`.
- `cwd` is a private temp directory; `stdin` is `DEVNULL`; stdout/stderr are pipes; on Windows, `CREATE_NO_WINDOW` is set.
- A 120-second timeout kills the process tree. stdout is capped at `PARSER_MAX_STDOUT_MB=8`; exceeding the cap is `parser_output_limit`. A non-zero exit, a killed process, or unparseable JSON is `parser_crashed`.
- The worker returns JSON `{ok: true, document: ...}` or `{ok: false, error_code, message}`. Error messages are fixed and contain no document text, paths, or stack traces.
- Temp files are removed in `finally`, including on timeout and crash.

**This is not a security sandbox.** It reduces accidental damage and isolates parser crashes, but a parser exploit can still reach the host user, filesystem, and network available to that user. Public deployment requires a container sandbox or an accepted-risk ADR. Malware scanning is out of scope for v1; the system assumes trusted users/private beta and serves downloads as attachments. OCR, PDF structural table extraction, DOCX footnotes/text boxes/tracked changes, and macro execution are out of scope.

## 8. Error codes and messages

| `errorCode` | Stage | Safe message |
| --- | --- | --- |
| `encrypted_document` | PDF | Encrypted documents are not supported. |
| `malformed_document` | PDF/DOCX | The file could not be read. |
| `macro_enabled_document` | DOCX | Macro-enabled documents are not supported. |
| `scanned_document` | PDF | The PDF has no usable text layer. |
| `document_no_text` | PDF | The document contains no extractable text. |
| `document_too_many_pages` | PDF | The PDF exceeds the page limit. |
| `document_docx_uncompressed_too_large` | DOCX | The DOCX expands beyond the allowed size. |
| `document_docx_compression_ratio_exceeded` | DOCX | The DOCX has an unsafe compression ratio. |
| `document_text_encoding_unsupported` | TXT | The text encoding is not supported. |
| `document_extracted_text_too_large` | All | The document contains too much text. |
| `document_too_many_chunks` | All | The document produces too many chunks. |
| `chunk_exceeds_hard_cap` | All | A chunk exceeds the model token limit. |
| `chunking_failed` | All | The document could not be prepared. |
| `parser_timeout` | All | Document parsing timed out. |
| `parser_crashed` | All | Document parsing failed. |
| `parser_output_limit` | All | Document parsing produced too much output. |
| `embedding_failed` | All | The document could not be indexed. |
| `ingestion_stalled` | All | Ingestion exceeded the processing window. |
| `document_storage_missing` | All | The original file is no longer available. |
| `cleaning_failed` | All | The document could not be prepared. |
| `index_write_failed` | All | The document index could not be saved. |

Messages are fixed constants. They never include parser output, file content, storage paths, or stack traces. `error_message` is at most 500 characters in the database.

## 9. Metadata and citation fields

Extraction produces blocks with `block_index`, `block_type` (`paragraph`, `heading`, `table_row`, `list_item`), `text`, `page_number`, `section`, `heading_level`, and `metadata`. Pages carry `page_number`, blocks, `char_count`, `is_empty`, and `has_images`.

Chunks preserve the citation metadata the API needs: `document_id`, `chunk_index`, `page_start`, `page_end`, `section`, `content_hash`, and `token_count`. DOCX/TXT page fields are null. A citation snapshot stores `document_name`, page range, section, snippet, score, and content hash; the snippet is built from the stored chunk, not re-extracted from the file.

## 10. Fixtures and tests

**Not run. Required before document processing is accepted.**

| Fixture | Expected |
| --- | --- |
| Normal multi-page PDF with headings and a table | Blocks in order; 1-based pages; TOC sections where present; table text retained; chunks within limits. |
| PDF with one empty page | Warning; other pages extracted; no failure. |
| Scanned PDF (images, no text) | `scanned_document`; no chunks. |
| Encrypted PDF | `encrypted_document`; no chunks. |
| Malformed/truncated PDF | `malformed_document`; no chunks. |
| PDF with 301 pages | `document_too_many_pages`; no chunks. |
| PDF with Unicode text | NFKC applied; text preserved; hash stable. |
| DOCX with paragraphs, headings, and tables in order | Body order preserved; headings set sections; table rows as blocks; page fields null. |
| DOCX with merged cells | Warning; text retained; no crash. |
| DOCX with `vbaProject.bin` | `macro_enabled_document`; no chunks. |
| DOCX zip bomb (ratio >100 or >100 MiB) | Typed archive error; no extraction. |
| Malformed DOCX | `malformed_document`; no chunks. |
| TXT UTF-8, UTF-16 LE/BE, cp1252 | Correct encoding recorded; text decoded. |
| TXT with NUL/binary signature in the first 8 KiB | Upload `415 unsupported_media_type`; no row or object. |
| TXT with invalid byte sequences | `document_text_encoding_unsupported`; no mojibake. |
| 20 MiB + 1 byte file | Upload 413; no row/object. |
| Extracted text >1,000,000 chars | `document_extracted_text_too_large`; no chunks. |
| Document producing >2,000 chunks | `document_too_many_chunks`; no chunks. |
| Parser hang | `parser_timeout`; process tree killed; temp files removed. |
| Parser crash | `parser_crashed`; no API process crash. |
| Parser stdout above 8 MiB | `parser_output_limit`; process killed; temp files removed. |
| Fixed chunk fixture | Expected token counts, page/section, overlap, hashes; identical on repeat. |
| Chunk above 256 encoded tokens | `chunk_exceeds_hard_cap`; no embedding. |

Additional assertions:

- No temp file or parser process survives a failure.
- No partial chunks exist after any ingestion failure.
- `token_count` is the encoded count including `[CLS]`/`[SEP]`; no chunk exceeds 256.
- Page/section metadata matches the source; DOCX/TXT pages are null.
- Re-running extraction/chunking on the same fixture produces identical chunks and hashes.
- Error messages contain no document text, paths, or stack traces.

## 11. Residual risks and limitations

| # | Risk | Status |
| --- | --- | --- |
| DP1 | Parser subprocess is not a sandbox; a parser exploit can reach the host. | Accepted for private beta; container sandbox required before public deployment (O10). |
| DP2 | No malware scanning. | Trusted users/private beta; downloads as attachments. |
| DP3 | No OCR; scanned PDFs fail visibly. | Accepted for v1. |
| DP4 | PDF tables are flattened; structure is lost. | Documented; no structural table extraction. |
| DP5 | DOCX footnotes, text boxes, tracked changes, and headers/footers are not extracted. | Documented; section/page metadata may be incomplete. |
| DP6 | DOCX page numbers are unavailable. | Citations use sections; pages null. |
| DP7 | TXT encoding heuristics can mis-detect legacy encodings. | Reject high replacement ratios; record encoding. |
| DP8 | PDF headers/footers are retained. | Warning only in v1. |
| DP9 | Repeated boilerplate can produce near-duplicate chunks. | Retrieval dedupes; exact duplicate chunk texts are dropped within a document. |
| DP10 | The 220/40 chunk configuration is untuned. | Evaluate recall/citation support; change only by ADR. |
| DP11 | `MAX_INGEST_SECONDS` vs parser timeout interaction. | Parser timeout is shorter; worker enforces the overall deadline. |
| DP12 | Zip metadata can lie about uncompressed size. | Guard uses central-directory values and still bounds extraction by chars/time; container sandbox is the real fix. |

No document has been parsed, no parser subprocess has run, and no fixture has been executed. This contract is **Proposed** and must be verified before ingestion is considered complete.
