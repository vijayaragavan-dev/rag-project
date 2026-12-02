# API Contracts — Enterprise AI Knowledge Assistant

**Status: Proposed design — not implemented or tested.**

- **Date:** 2026-11-28
- **Owner:** `backend-specialist`, reviewed by `rag-architect`
- **Authority:** `architecture-decisions.md` D5, D6, D8, D9, D10, D11. If this document conflicts with the register, the register wins.
- **Scope:** HTTP surface for v1: endpoints, request/response schemas, status codes, error catalog, pagination, rate limits, headers, examples, and the API test matrix.
- **Evidence:** no route exists, no request has been served, and no API test has run. Every shape and status below is **Proposed**.

## 1. Conventions

- **Base path:** `/api/v1`. Health probes are root-level `/health` and `/ready`.
- **Encoding:** JSON UTF-8 for bodies and responses; `multipart/form-data` only for upload.
- **Field casing:** camelCase at the API boundary; snake_case in the database. The error envelope's `request_id` is the deliberate snake_case exception.
- **Content type:** `application/json; charset=utf-8` for JSON responses.
- **Trailing slashes:** not used; `/documents/` is not a distinct route.
- **Time:** ISO 8601 UTC with `Z`, for example `2026-11-28T10:00:00Z`.
- **IDs:** UUID strings. A malformed UUID in a path or body is `422 validation_error`, not 404.
- **Authentication:** `Authorization: Bearer <Supabase access token>` on every route except `/health` and `/ready`. See `authentication-and-authorization.md`.
- **Authorization:** owner-only. A resource that is absent **or** owned by another user returns the same 404.
- **No direct data access:** the frontend uses Supabase JS for Auth only; all application reads/writes go through this API.
- **Idempotency:** no `Idempotency-Key` header in v1. Identical upload bytes are deduplicated by `(user_id, contentHash)`. Chat double-submit can create two turns; that is a recorded open decision (O19).

## 2. Endpoint summary

| Method | Path | Auth | Success | Purpose |
| --- | --- | --- | --- | --- |
| POST | `/api/v1/documents` | Bearer | 201 | Upload a PDF, DOCX, or TXT. |
| GET | `/api/v1/documents` | Bearer | 200 | List the caller's documents. |
| GET | `/api/v1/documents/{id}` | Bearer | 200 | Read one document. |
| DELETE | `/api/v1/documents/{id}` | Bearer | 204 or 202 | Delete a document and its chunks. |
| POST | `/api/v1/documents/{id}/retry` | Bearer | 202 | Retry a failed ingestion. |
| GET | `/api/v1/documents/{id}/download-url` | Bearer | 200 | Get a 60-second signed download URL. |
| POST | `/api/v1/chat` | Bearer | 200 | Ask a grounded question. |
| GET | `/api/v1/conversations` | Bearer | 200 | List the caller's conversations. |
| GET | `/api/v1/conversations/{id}/messages` | Bearer | 200 | Read a conversation's messages. |
| DELETE | `/api/v1/conversations/{id}` | Bearer | 204 | Delete a conversation and its messages. |
| GET | `/health` | None | 200 | Liveness. |
| GET | `/ready` | None | 200 or 503 | Readiness, including a database check. |

## 3. Common schemas

### 3.1 Error envelope

```json
{
  "error": {
    "code": "document_not_found",
    "message": "The requested document does not exist.",
    "details": null,
    "request_id": "3b1f0c8e-9a2d-4c6b-8f1e-7d0a2b4c6e8f"
  }
}
```

- `code` is a stable machine-readable string.
- `message` is safe to show to a user; it never contains SQL, stack traces, provider payloads, secrets, or document text.
- `details` is an object or null; its shape is code-specific.
- `request_id` is a UUID, echoed in `X-Request-ID`, and never used for authorization.
- Every error response carries `X-Request-ID`. A 500 logs the stack server-side and returns only `internal_error`.

### 3.2 Pagination

Request: `limit` (default 20, minimum 1, maximum 100), `offset` (default 0, minimum 0, maximum 10,000). A violation is `422 validation_error`.

Response:

```json
{"items": [], "total": 0, "limit": 20, "offset": 0}
```

- `total` is the filtered count for the caller.
- Ordering is fixed per endpoint; clients must not assume a different order.
- Lists are never unbounded.

### 3.3 Document

```json
{
  "id": "6f1c2a7e-3b4d-4f8a-9c1e-2d5b7a9f0e11",
  "filename": "policy.pdf",
  "mimeType": "application/pdf",
  "sizeBytes": 184320,
  "pageCount": 12,
  "status": "pending",
  "errorCode": null,
  "errorMessage": null,
  "ingestionAttempts": 0,
  "chunkCount": 0,
  "createdAt": "2026-11-28T10:00:00Z",
  "updatedAt": "2026-11-28T10:00:00Z"
}
```

- `status` is `pending`, `processing`, `ready`, `failed`, or `deleting`. A `deleting` row is not returned by GET or list; it appears only in the 202 delete body.
- `pageCount` is null for DOCX/TXT.
- `errorCode`/`errorMessage` are null unless `status="failed"`. `errorMessage` is at most 500 characters.
- `ingestionAttempts` is 0–3.
- `chunkCount` is 0 until `ready`.
- `storagePath`, `contentHash`, `userId`, and `metadata` are never returned.

### 3.4 Citation

```json
{
  "citationId": "S1",
  "documentId": "6f1c2a7e-3b4d-4f8a-9c1e-2d5b7a9f0e11",
  "chunkId": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
  "chunkIndex": 3,
  "documentName": "policy.pdf",
  "pageStart": 3,
  "pageEnd": 3,
  "section": "Retention",
  "snippet": "Records are retained for seven years...",
  "score": 0.8123,
  "contentHash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "sourceAvailable": true
}
```

- `citationId` is assigned contiguously (`S1..Sn`) over all supplied context blocks. The returned list is the cited subset, so it may skip IDs (for example `S1`, `S3`).
- `pageStart`/`pageEnd` are both null or both 1-based; DOCX/TXT are null.
- `snippet` is server-built, plain text, at most 500 characters. After source deletion it is exactly `[source deleted]`.
- `score` is 0–1 with four decimals.
- `sourceAvailable` is computed at read time; it is never stored. A deleted or non-ready source yields false.
- JSONB stores these fields in snake_case; the API maps them to camelCase.

### 3.5 Message

```json
{
  "id": "2e4f1a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b",
  "role": "assistant",
  "content": "The uploaded documents do not contain enough information to answer this question.",
  "answerStatus": "insufficient_evidence",
  "citations": [],
  "model": null,
  "usage": null,
  "createdAt": "2026-11-28T10:06:01Z"
}
```

- User messages have `answerStatus=null`, `citations=[]`, `model=null`, `usage=null`.
- Assistant messages have a non-null `answerStatus`.
- An `answered` assistant message always has at least one citation; the example above is the `insufficient_evidence` shape.
- `usage` is null when the provider does not report it; it is also null for `insufficient_evidence` even when the model was called and declared insufficient evidence.

## 4. Documents

### 4.1 `POST /api/v1/documents`

**Request:** `multipart/form-data` with one file field named `file`. Exactly one file. Additional fields are ignored.

**Validation precedence (first failure wins):**

1. Missing/invalid JWT → `401`.
2. Upload rate limit exhausted → `429 rate_limit_exceeded` before the body is parsed.
3. `Content-Type` is not `multipart/form-data` with a boundary → `415 unsupported_media_type`.
4. `Content-Length` above 20 MiB plus multipart overhead → `413 upload_too_large` (fast path). The file-byte cap remains authoritative when `Content-Length` is absent.
5. Stream to a private temp file; enforce 20 MiB on file bytes; compute SHA-256 incrementally. Zero bytes → `422 empty_document`.
6. Filename missing/empty after sanitization → `422 validation_error`. Sanitize path components, control characters, and Unicode NFC; cap at 255 characters. Extension is lowercased and must be `pdf`, `docx`, or `txt` → otherwise `415 unsupported_media_type`.
7. Declared MIME must equal the canonical MIME for the extension → otherwise `415 unsupported_media_type`. `application/octet-stream` is rejected in v1.
8. Magic/container check: PDF header `%PDF-` within the first 1024 bytes; DOCX a valid ZIP containing `[Content_Types].xml` and `word/document.xml`; TXT no known binary signature and no NUL in the first 8 KiB. A type mismatch → `415`; a structurally broken container → `422 malformed_document`.
9. Duplicate lookup on `(user_id, contentHash)` among non-`deleting` rows → `409 duplicate_document` with `{documentId, status}`. A duplicate of a failed document still returns 409 so the client can offer retry.
10. Upload the object to bucket `documents` at `{user_id}/{document_id}/{uuid}.{ext}` with the service role → failure `503 storage_unavailable`.
11. Insert the `documents` row as `pending`, attempts 0, chunkCount 0, pageCount null, errors null. A unique race → delete the object, `409`. Other DB failure → delete the object, `503 database_unavailable`.
12. Schedule ingestion after commit. A scheduling failure is logged; the response is still 201 because the worker's 5-second pending poll will claim it.
13. `finally`: delete the temp file.

**Ingestion-time, not upload-time.** PDF encryption and page count, DOCX zip bounds and macros, TXT decoding, scanned-PDF detection, extracted-character limits, chunk limits, parser timeout, and the ingest deadline are enforced during ingestion. They surface as `status="failed"` with an `errorCode`, not as an upload 4xx. This is a deliberate D8 decision: upload stays fast and bounded by bytes and container signature; deep structural checks happen in the worker.

**Success:** `201`, `Location: /api/v1/documents/{id}`, body is a `Document` with `status="pending"`.

**Errors:** `400`, `401`, `409`, `413`, `415`, `422`, `429`, `503`.

### 4.2 `GET /api/v1/documents`

**Query:** `limit`, `offset`, `status` optional (`pending`, `processing`, `ready`, `failed`). `status=deleting` is `422 validation_error`; deleting rows are never listed.

Always filter `user_id = current_user` in SQL and rely on RLS. Order `created_at DESC, id DESC`. `total` is the filtered count.

**Success:** `200` with `{items: Document[], total, limit, offset}`. Empty is `items: [], total: 0`.

**Errors:** `401`, `422`, `503`.

### 4.3 `GET /api/v1/documents/{id}`

Load by `(id, user_id)` and exclude `deleting`. Absent, cross-user, or deleting → `404 document_not_found` with the same message.

**Success:** `200 Document`.

**Errors:** `401`, `404`, `422` (malformed UUID), `503`.

### 4.4 `DELETE /api/v1/documents/{id}`

Deletion order is privacy-forward and matches `database-design.md` §8.3:

1. Load the owned document; absent or cross-user → `404`. A `deleting` row is loaded here, unlike `GET /documents/{id}`, which returns `404` for it.
2. Already `deleting` → retry cleanup and return `202 {documentId, status:"deleting"}` (idempotent).
3. In one transaction: set `status="deleting"`, clear errors, and redact every citation snippet for this document in the caller's messages to `[source deleted]`. If the transaction fails → `503 database_unavailable`, no state change.
4. Delete the storage object. "Not found" counts as success.
5. Delete the document row; chunks cascade.
6. If ingestion was in flight when step 3 committed, return `202 {documentId, status:"deleting"}`. If deletion completed synchronously with no ingestion in flight, return `204`.
7. Storage failure → keep `deleting`, return `503 storage_cleanup_pending` with `Retry-After: 5`. Citations are already redacted.
8. DB failure after storage deletion → `503 database_unavailable`; the row stays `deleting` and reconciliation removes it.

**Errors:** `401`, `404`, `503`.

### 4.5 `POST /api/v1/documents/{id}/retry`

- Absent or cross-user → `404`.
- Status not `failed` → `409 document_not_retryable` with `{status}`.
- `ingestionAttempts >= 3` → `409 retry_limit_reached` with `{ingestionAttempts: 3, maxAttempts: 3}`.
- Otherwise a conditional `failed → pending` update clears `errorCode`, `errorMessage`, `processingStartedAt`, `ingestedAt`, and sets `chunkCount=0`; attempts are retained; the task is scheduled; `202 Document` with `status="pending"`.
- A lost race → `409 document_not_retryable`.

**Errors:** `401`, `404`, `409`, `503`.

### 4.6 `GET /api/v1/documents/{id}/download-url`

- Absent or cross-user → `404`.
- `deleting` → `404`.
- `pending`, `processing`, or `failed` → `409 document_not_ready` with `{status}`. Only `ready` documents are downloadable.
- `ready` → create a 60-second signed URL for the stored object with `Content-Disposition: attachment`; `200 {url, expiresAt}`.
- `Cache-Control: no-store`; the URL is never logged or returned in an error.
- This is the only download path: no storage policy grants `authenticated` or `anon` direct read access (ADR 0003).
- URL generation failure → `503 storage_unavailable`.

**Errors:** `401`, `404`, `409`, `503`.

## 5. Chat

### 5.1 `POST /api/v1/chat`

**Request:**

```json
{
  "question": "How long are records retained?",
  "conversationId": "0a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
  "documentIds": ["6f1c2a7e-3b4d-4f8a-9c1e-2d5b7a9f0e11"]
}
```

- `question`: required, trimmed, 1–2000 characters, ≤256 encoded MiniLM tokens. Violations → `422 question_too_long` (or `validation_error` for an empty question).
- `conversationId`: optional UUID. Absent → a new conversation is created on success. Present → load by `(id, user_id)`; absent or cross-user → `404 conversation_not_found`.
- `documentIds`: optional array of UUIDs, deduplicated, maximum 20. Empty array → `422 validation_error`. It is a per-turn retrieval filter and is not persisted. A missing or cross-user ID → `404 document_not_found`; an owned non-`ready` document → `409 document_not_ready` with `{documentIds}`.
- Unknown body fields are rejected by the Pydantic model (`extra="forbid"`) to catch typos.

**Flow:**

1. Verify JWT; apply the chat rate limit.
2. Validate the question and token count in a thread pool.
3. Load conversation history: the last 6 messages (3 turns) before this turn, oldest→newest, at most 800 estimated tokens. History is conversation context, never evidence.
4. Validate `documentIds` ownership and readiness.
5. Encode the question with the same model/revision/preprocessing as ingestion. Model unavailable → `503 embedding_unavailable`.
6. Retrieve through `match_document_chunks` with top-k 8 and minimum similarity 0.30. DB failure → `503 retrieval_failed`.
7. If no chunk survives, or selected context is below the 40-token minimum, persist the user and assistant messages with `answer_status="insufficient_evidence"`, the fixed message, and no citations; create the conversation if needed; return `200`. **No Gemini call.**
8. Deduplicate, budget to 6000 estimated context tokens, drop the lowest-ranked blocks that do not fit, and assign `S1..Sn` to the survivors.
9. Build the grounded prompt with a per-request nonce fence and call Gemini with a 30-second overall deadline.
10. Normalize the provider result. On success, validate every `[S<n>]` against the supplied blocks and every citation against a retrieved chunk.
11. Invalid or missing citations → one stricter retry. A second failure → `502 generation_invalid_citation`; **nothing is persisted** (no conversation, no user message, no assistant message).
12. On success, persist the conversation (if new), the user message, the assistant message, and `conversations.updated_at` in one transaction, locking the conversation row. If the conversation was deleted during generation → `404`, nothing persisted. DB failure → `503 database_unavailable`, nothing persisted.
13. Return `200`.

**Response:**

```json
{
  "conversationId": "0a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
  "userMessageId": "1c3d5e7f-9a0b-4c1d-8e2f-3a4b5c6d7e8f",
  "assistantMessageId": "2e4f1a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b",
  "answer": "Retention is seven years [S1].",
  "answerStatus": "answered",
  "citations": [
    {
      "citationId": "S1",
      "documentId": "6f1c2a7e-3b4d-4f8a-9c1e-2d5b7a9f0e11",
      "chunkId": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
      "chunkIndex": 3,
      "documentName": "policy.pdf",
      "pageStart": 3,
      "pageEnd": 3,
      "section": "Retention",
      "snippet": "Records are retained for seven years...",
      "score": 0.8123,
      "contentHash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "sourceAvailable": true
    }
  ],
  "model": "gemini-configured-model",
  "usage": {"inputTokens": 812, "outputTokens": 24, "totalTokens": 836},
  "createdAt": "2026-11-28T10:06:01Z"
}
```

**Answer statuses.**

| Status | HTTP | Answer | Citations | Model | Persisted |
| --- | --- | --- | --- | --- | --- |
| `answered` | 200 | Model answer with `[S<n>]` | ≥1, cited subset | Set | Yes |
| `insufficient_evidence` | 200 | Fixed message | `[]` | null | Yes |
| `blocked` | 200 | Fixed message | `[]` | Set if known | Yes |

Fixed messages (proposed constants, change-controlled):

- `INSUFFICIENT_EVIDENCE_ANSWER = "The uploaded documents do not contain enough information to answer this question."`
- `BLOCKED_ANSWER = "This request could not be answered because the generated response was blocked by the safety system."`

`insufficient_evidence` has two paths: retrieval produced no usable evidence (no Gemini call), or the model declared insufficient evidence (Gemini was called, but its text is discarded in favor of the fixed message). In both cases `model` is null and `usage` is null.

**Provider mapping.**

| Provider condition | HTTP | Code | Persistence |
| --- | --- | --- | --- |
| Timeout / deadline | 504 | `generation_timeout` | Nothing |
| 429 / quota | 503 + `Retry-After` | `generation_unavailable` | Nothing |
| 5xx | 503 + `Retry-After` when known | `generation_unavailable` | Nothing |
| 400 invalid request | 500 | `generation_request_invalid` | Nothing |
| 401/403 | 500 | `generation_configuration_error` | Nothing |
| Empty/malformed response | 502 | `generation_failed` | Nothing |
| `MAX_TOKENS` finish | 502 | `generation_incomplete` | Nothing |
| Invalid/missing citations after one retry | 502 | `generation_invalid_citation` | Nothing |
| Safety block | 200 | `answerStatus="blocked"` | Assistant message with fixed text |

Any chat 5xx persists nothing. This is a contract, not an implementation detail; the frontend can retry without creating a duplicate turn.

**Errors:** `400`, `401`, `404`, `409`, `422`, `429`, `500`, `502`, `503`, `504`.

## 6. Conversations

### 6.1 `GET /api/v1/conversations`

Own rows only, ordered `updated_at DESC, id DESC`, paginated.

```json
{
  "items": [
    {
      "id": "0a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d",
      "title": "How long are records retained?",
      "createdAt": "2026-11-28T10:06:00Z",
      "updatedAt": "2026-11-28T10:06:01Z"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

`title` is null until the first turn is persisted, then set once from the first question: whitespace-collapsed, control characters removed, truncated to 80 characters. A later turn does not change it.

**Errors:** `401`, `422`, `503`.

### 6.2 `GET /api/v1/conversations/{id}/messages`

Own conversation only; absent or cross-user → `404 conversation_not_found`. Messages ordered `created_at ASC, id ASC`, paginated.

```json
{
  "items": [
    {
      "id": "1c3d5e7f-9a0b-4c1d-8e2f-3a4b5c6d7e8f",
      "role": "user",
      "content": "How long are records retained?",
      "answerStatus": null,
      "citations": [],
      "model": null,
      "usage": null,
      "createdAt": "2026-11-28T10:06:00Z"
    },
    {
      "id": "2e4f1a3b-4c5d-4e6f-8a9b-0c1d2e3f4a5b",
      "role": "assistant",
      "content": "Retention is seven years [S1].",
      "answerStatus": "answered",
      "citations": [
        {
          "citationId": "S1",
          "documentId": "6f1c2a7e-3b4d-4f8a-9c1e-2d5b7a9f0e11",
          "chunkId": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
          "chunkIndex": 3,
          "documentName": "policy.pdf",
          "pageStart": 3,
          "pageEnd": 3,
          "section": "Retention",
          "snippet": "Records are retained for seven years...",
          "score": 0.8123,
          "contentHash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
          "sourceAvailable": true
        }
      ],
      "model": "gemini-configured-model",
      "usage": {"inputTokens": 812, "outputTokens": 24, "totalTokens": 836},
      "createdAt": "2026-11-28T10:06:01Z"
    }
  ],
  "total": 2,
  "limit": 20,
  "offset": 0
}
```

`sourceAvailable` is computed in one extra query over the distinct citation chunk IDs on the page; it is not stored. A deleted source returns the snapshot with `snippet="[source deleted]"` and `sourceAvailable=false`. The answer text is not rewritten.

**Errors:** `401`, `404`, `422`, `503`.

### 6.3 `DELETE /api/v1/conversations/{id}`

Own conversation only; absent or cross-user → `404`. Hard delete; messages cascade; `204` with no body. This is the full-erasure option for citation snapshots and answer text.

**Errors:** `401`, `404`, `503`.

## 7. Health and readiness

### 7.1 `GET /health`

`200 {"status":"ok"}`. No auth, no database, no version, no environment, no dependency details. Used for liveness.

### 7.2 `GET /ready`

Runs `SELECT 1` with a 2-second timeout (`DATABASE_READY_TIMEOUT_SECONDS`) against the configured pool. It does not call Gemini or Storage.

- Ready: `200 {"status":"ready","checks":{"database":"ok"}}`, `Cache-Control: no-store`.
- Not ready: `503` with the error envelope, `code="not_ready"`, and `details.checks` naming each failing check: `database="unavailable"` when the probe failed or timed out, `database="not_configured"` when `DATABASE_URL` is absent or the client has no engine (including after disposal).

The embedding-model check (`checks.embeddingModel`, values `ok` / `not_loaded` / `mismatch`) is **not implemented yet**; the model arrives with the RAG milestone, so `checks` currently contains only `database`. Clients must treat `checks` as an open object rather than assuming a fixed key set.

No secrets, connection strings, host names, SQL, model paths, or migration state are returned. Restrict at the network layer if the deployment exposes probes publicly.

## 8. Error catalog

`Persisted` answers whether a document, conversation, or message row survives the error.

| Code | HTTP | When | User-safe message | Retryable | Persisted |
| --- | --- | --- | --- | --- | --- |
| `unauthorized` | 401 | Missing/malformed Authorization | Authentication is required. | No | No |
| `invalid_token` | 401 | Signature/alg/iss/aud/role/sub invalid | The authentication token is invalid. | No | No |
| `token_expired` | 401 | `exp`/`nbf` outside leeway | The authentication token has expired. | No | No |
| `auth_unavailable` | 503 | JWKS unreachable, no cached keys | Authentication is temporarily unavailable. | Yes | No |
| `forbidden` | 403 | Reserved; no v1 trigger | You do not have permission to perform this action. | No | No |
| `bad_request` | 400 | Malformed JSON or multipart | The request could not be parsed. | No | No |
| `validation_error` | 422 | Schema, query, or path violation | The request is invalid. | No | No |
| `request_too_large` | 413 | JSON body > 1 MiB | The request body is too large. | No | No |
| `not_found` | 404 | Unknown route | The requested resource was not found. | No | No |
| `method_not_allowed` | 405 | Wrong verb | The HTTP method is not allowed. | No | No |
| `rate_limit_exceeded` | 429 | Upload/chat bucket empty | Too many requests. Try again later. | Yes | No |
| `internal_error` | 500 | Unhandled or configuration error | An unexpected error occurred. | No | No |
| `database_unavailable` | 503 | DB timeout/connection failure | The service is temporarily unavailable. | Yes | No |
| `storage_unavailable` | 503 | Storage upload or signed-URL failure | File storage is temporarily unavailable. | Yes | No |
| `storage_cleanup_pending` | 503 | Storage delete failed during document deletion | File cleanup is still pending. | Yes | Row stays `deleting` |
| `not_ready` | 503 | Readiness database or embedding check failed | The service is not ready. | Yes | No |
| `document_not_found` | 404 | Absent, cross-user, or deleting | The requested document does not exist. | No | No |
| `duplicate_document` | 409 | Same user + content hash | This document has already been uploaded. | No | Existing row |
| `upload_too_large` | 413 | File bytes > 20 MiB | The file exceeds the 20 MiB limit. | No | No |
| `unsupported_media_type` | 415 | Extension/MIME/magic mismatch | Only PDF, DOCX, and TXT files are supported. | No | No |
| `empty_document` | 422 | Zero-byte file | The file is empty. | No | No |
| `malformed_document` | 422 | Upload container cannot be read | The file could not be read. | No | No |
| `document_not_retryable` | 409 | Status ≠ `failed` | Only failed documents can be retried. | No | No |
| `retry_limit_reached` | 409 | Attempts = 3 | This document has reached the retry limit. | No | No |
| `document_not_ready` | 409 | Download/chat filter not ready | The document is not ready for this operation. | No | No |
| `conversation_not_found` | 404 | Absent or cross-user | The requested conversation does not exist. | No | No |
| `question_too_long` | 422 | >2000 chars or >256 tokens | The question is too long. | No | No |
| `generation_timeout` | 504 | Gemini deadline exceeded | Answer generation timed out. | Yes | No |
| `generation_unavailable` | 503 | Gemini 429/5xx after retries | Answer generation is temporarily unavailable. | Yes | No |
| `generation_request_invalid` | 500 | Provider rejected the request shape | The answer could not be generated. | No | No |
| `generation_configuration_error` | 500 | Provider auth/config failure | The answer could not be generated. | No | No |
| `generation_failed` | 502 | Empty/malformed provider response | The answer could not be generated. | Yes | No |
| `generation_incomplete` | 502 | `MAX_TOKENS` finish | The answer was incomplete and was discarded. | Yes | No |
| `generation_invalid_citation` | 502 | Invalid citations after one retry | The answer could not be validated against the sources. | Yes | No |
| `embedding_unavailable` | 503 | Model not loaded or encode failed | The embedding service is temporarily unavailable. | Yes | No |
| `retrieval_failed` | 503 | Vector query failure | Document retrieval is temporarily unavailable. | Yes | No |

**Ingestion error codes** are not HTTP errors. They appear in `Document.errorCode` after a 201 upload:

| `errorCode` | Meaning |
| --- | --- |
| `encrypted_document` | PDF is password-protected or encrypted. A standard encrypted DOCX is an OLE container and fails the upload ZIP signature check with `415 unsupported_media_type`. |
| `malformed_document` | Parser cannot read the file, or a DOCX entry path/archive rule is violated. |
| `macro_enabled_document` | DOCX contains `vbaProject.bin` or is otherwise macro-enabled. |
| `scanned_document` | PDF has no usable text layer (scanned). |
| `document_no_text` | No extractable text. |
| `document_too_many_pages` | PDF exceeds 300 pages. |
| `document_docx_uncompressed_too_large` | DOCX expands beyond 100 MiB. |
| `document_docx_compression_ratio_exceeded` | DOCX compression ratio exceeds 100:1. |
| `document_text_encoding_unsupported` | TXT cannot be decoded safely. |
| `document_extracted_text_too_large` | Extracted/cleaned text exceeds 1,000,000 characters. |
| `document_too_many_chunks` | Chunk count exceeds 2,000. |
| `chunk_exceeds_hard_cap` | A chunk exceeds 256 encoded tokens. |
| `chunking_failed` | Defensive chunking failure not covered by a more specific code. |
| `parser_timeout` | Parser exceeded 120 seconds. |
| `parser_crashed` | Parser subprocess failed or was killed. |
| `parser_output_limit` | Parser stdout exceeded the 8 MiB cap. |
| `embedding_failed` | Embedding model or validation failed. |
| `ingestion_stalled` | Processing exceeded the 300-second worker deadline or the 15-minute stale window. |
| `document_storage_missing` | Original object is missing on retry. |
| `cleaning_failed` | Defensive cleaning failure. |
| `index_write_failed` | Final chunk/status transaction failed. |

`errorMessage` is a fixed safe sentence per code, at most 500 characters. It never includes parser output, file content, paths, or stack traces.

The HTTP error envelope code and `Document.errorCode` are separate namespaces. `malformed_document` can appear as a `422` envelope code for an unreadable upload container and as a `Document.errorCode` for a parser failure; the response shape and stage distinguish them.

## 9. Headers, CORS, and middleware

### 9.1 Request ID

- Accept an inbound `X-Request-ID` only if it matches `^[A-Za-z0-9._-]{8,64}$`; otherwise generate a UUIDv4.
- Echo it on every response, including errors, and include it in every log line.
- It is never used for authorization or as a database key.

### 9.2 Response headers

- `X-Request-ID` on every response.
- `Cache-Control: no-store` for `/api/v1/*`.
- `X-Content-Type-Options: nosniff`.
- `Referrer-Policy: no-referrer`.
- `X-Frame-Options: DENY`.
- `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'` on API responses.
- `Permissions-Policy: camera=(), microphone=(), geolocation=()`.
- HSTS only in production over TLS.
- `WWW-Authenticate: Bearer` on 401.
- `Retry-After` on 429 and 503 when a retry interval is known.
- `Location` on 201.
- No `Server` header or framework version.

### 9.3 CORS

- Explicit `CORS_ORIGINS` allowlist; `*` is rejected at startup.
- Methods: `GET`, `POST`, `DELETE`, `OPTIONS`.
- Headers: `Authorization`, `Content-Type`, `X-Request-ID`.
- Expose: `X-Request-ID`, `Retry-After`, `Location`.
- `allow_credentials=false`; authentication uses a Bearer header, not cookies.
- `max_age=600`.
- Preflight is unauthenticated. A disallowed origin receives no `Access-Control-Allow-Origin`; Starlette may return a plain 400 outside the envelope, which is accepted.

### 9.4 Middleware order

Outermost → innermost: CORS → Request ID → Security headers → Body-size limit → Access log → Exception mapping → Router. Auth and rate-limit dependencies run inside the route, auth first. Exception mapping sits inside Request ID so every 500 carries the envelope and `X-Request-ID`.

### 9.5 Body limits

- JSON bodies: 1 MiB; over → `413 request_too_large`.
- Multipart upload: 20 MiB file cap, enforced while streaming.
- Proxy limits must be at least the application limits so the envelope is preserved.

### 9.6 Rate limits

| Bucket | Limit | Key | Response |
| --- | --- | --- | --- |
| Upload | 20 per hour | `user_id` | `429 rate_limit_exceeded`, `Retry-After`, `details {retryAfterSeconds, limit, windowSeconds}` |
| Chat | 10 per minute | `user_id` | Same |

The limiter is an in-process token bucket behind an async lock, with idle cleanup. It resets on restart and is per instance. This is an explicit `AGENTS.md` §14 exception for v1; multi-instance deployment requires a shared store or gateway (O14). Auth runs before the limiter; the upload limiter runs before the body is parsed.

### 9.7 OpenAPI

Enabled in development. Disabled or protected behind authentication in production. Every route declares request/response models and error responses; the schema is the API contract. Do not expose internal model names, storage paths, or secret-bearing settings in the schema.

## 10. Settings owned by this document

This table is the HTTP-facing view. Where a value also appears in `document-processing-contract.md` §6, `rag-pipeline.md` §5.5, or `database-design.md` §5.6, that document owns the detailed validation and the values must not diverge.

| Name | Type | Default | Validation |
| --- | --- | --- | --- |
| `APP_ENV` | enum | `development` | `development`, `test`, `staging`, `production`. |
| `API_V1_PREFIX` | str | `/api/v1` | Starts `/`, no trailing slash. |
| `LOG_LEVEL` | enum | `INFO` | DEBUG/INFO/WARNING/ERROR. |
| `LOG_FORMAT` | enum | `json` | `json` or `console`. |
| `ENABLE_API_DOCS` | bool | `true` | Warn if true in production. |
| `CORS_ORIGINS` | list[str] | `http://localhost:5173` | Absolute origins, no `*`, no path/query. |
| `CORS_ALLOW_CREDENTIALS` | bool | `false` | Must be false with a wildcard; wildcard is rejected anyway. |
| `SECURITY_HEADERS_ENABLED` | bool | `true` | — |
| `HSTS_ENABLED` | bool | `false` | Warn if false in production. |
| `HSTS_MAX_AGE_SECONDS` | int | `31536000` | ≥0. |
| `MAX_JSON_BODY_BYTES` | int | `1048576` | ≥1024. |
| `REQUEST_ID_HEADER` | str | `X-Request-ID` | Fixed. |
| `MAX_UPLOAD_MB` | int | `20` | 1–200; warn above proxy limit. |
| `MAX_QUESTION_CHARS` | int | `2000` | 1–10000. |
| `MAX_QUESTION_TOKENS` | int | `256` | 1–256. |
| `MAX_DOCUMENT_FILTER_IDS` | int | `20` | 1–20; hard maximum 20. |
| `CHAT_HISTORY_MESSAGES` | int | `6` | 0–20. |
| `CHAT_REQUEST_TIMEOUT_SECONDS` | int | `60` | 10–180. |
| `SIGNED_URL_TTL_SECONDS` | int | `60` | 30–300. |
| `RATE_LIMIT_ENABLED` | bool | `true` | — |
| `RATE_LIMIT_UPLOAD_PER_HOUR` | int | `20` | 1–1000. |
| `RATE_LIMIT_CHAT_PER_MINUTE` | int | `10` | 1–600. |
| `MAX_INGESTION_ATTEMPTS` | int | `3` | Fixed at 3; the DB check enforces 3 total attempts. |
| `STALE_INGESTION_MINUTES` | int | `15` | Fixed at 15; the stale-sweep SQL uses a 15-minute window. |
| `RETRIEVAL_TOP_K` | int | `8` | 1–20; owned by `rag-pipeline.md`. |
| `RETRIEVAL_MIN_SIMILARITY` | float | `0.30` | 0–1; owned by `rag-pipeline.md`. |

Secrets (`SUPABASE_SECRET_KEY`, `GEMINI_API_KEY`, `DATABASE_URL`, runtime role passwords, `SUPABASE_JWT_SECRET`) are never exposed by this API or listed in OpenAPI examples.

## 11. API test matrix

**Not run. Required before the API is accepted.**

### Auth and isolation

| ID | Case | Expected |
| --- | --- | --- |
| A1 | No Authorization header | 401 `unauthorized` |
| A2 | Malformed scheme, two headers, token in query | 401 |
| A3 | Expired token | 401 `token_expired` |
| A4 | Wrong issuer/audience/role, bad signature, `alg=none` | 401 `invalid_token` |
| A5 | User B GET/DELETE/retry/chat on A's document | 404, A's row intact |
| A6 | User B read/delete A's conversation | 404, intact |
| A7 | `userId` in body or query | Ignored or 422; never authoritative |

### Upload and documents

| ID | Case | Expected |
| --- | --- | --- |
| U1 | Valid PDF/DOCX/TXT | 201 pending + Location |
| U2 | Missing file / zero bytes | 422 `validation_error` / `empty_document` |
| U3 | `.exe`, `.pdf` with ZIP magic, MIME mismatch | 415 |
| U4 | File > 20 MiB | 413 `upload_too_large` |
| U5 | Path-traversal filename | Sanitized display name; generated storage path |
| U6 | Duplicate hash | 409 `duplicate_document` + existing ID |
| U7 | Concurrent duplicate race | One 201, one 409; loser's object removed |
| U8 | Storage failure | 503 `storage_unavailable`; no row |
| U9 | DB failure after object write | 503 `database_unavailable`; object cleaned up |
| U10 | 21st upload in an hour | 429 + `Retry-After` |
| U11 | Unauthenticated oversized upload | 401 before body processing |
| U12 | Encrypted/scanned/over-page PDF | 201 pending, then failed with the typed `errorCode` (not an upload 4xx) |
| D1 | List defaults, limit 101, negative offset | 20, 422, 422 |
| D2 | Status filter; only own rows; correct total | 200 |
| D3 | Get own / bad UUID / missing / cross-user / deleting | 200 / 422 / 404 / 404 / 404 |
| D4 | Response excludes `storagePath`, `contentHash`, `userId` | Assert absent |
| D5 | Delete ready/failed | 204, chunks gone, object deleted |
| D6 | Delete while processing | 202 `deleting`; worker aborts; row eventually gone |
| D7 | Delete storage failure | 503 `storage_cleanup_pending`; row `deleting`; snippets redacted |
| D8 | Delete DB failure after object removal | 503; row `deleting`; reconciliation retries |
| D9 | Second delete while deleting / after removal | 202 / 404 |
| D10 | Retry failed (attempts 1) | 202 pending, errors cleared |
| D11 | Retry ready/processing / attempts 3 | 409 `document_not_retryable` / `retry_limit_reached` |
| D12 | Retry cross-user | 404 |
| D13 | Download own ready / cross-user / processing / failed | 200 / 404 / 409 / 409 |
| D14 | Signed URL TTL ≤60 s, `no-store`, not logged | Assert |

### Chat and conversations

| ID | Case | Expected |
| --- | --- | --- |
| C1 | Valid answer with citations | 200, IDs, `S1..Sn`, score/snippet bounds |
| C2 | No documents or all below threshold | 200 insufficient, no Gemini call |
| C3 | New conversation | Created, title set, both messages persisted |
| C4 | Existing owned conversation | History used; IDs returned |
| C5 | Cross-user conversation | 404, no messages written |
| C6 | Empty / 2001-char / 257-token question | 422 |
| C7 | `documentIds` filter / cross-user / not-ready / >20 / empty | 200 / 404 / 409 / 422 / 422 |
| C8 | Invalid citation first try, valid retry | 200 |
| C9 | Invalid citation both tries | 502, no messages persisted |
| C10 | Provider timeout / 429 / 5xx | 504 / 503 / 503; nothing persisted |
| C11 | Provider empty/malformed | 502 `generation_failed`, nothing persisted |
| C12 | Safety block | 200 `blocked`, citations `[]`, assistant persisted |
| C13 | Model-declared insufficient | 200 fixed message, model/usage null |
| C14 | 11th chat in a minute | 429 |
| C15 | Persistence failure | 503, no partial rows |
| C16 | Source deleted after answer | Snapshot returned, `sourceAvailable=false`, snippet redacted |
| V1 | List conversations order/pagination/only own | 200, `updated_at DESC` |
| V2 | Messages order asc, pagination, total | 200 |
| V3 | Messages/delete cross-user | 404 |
| V4 | Delete own conversation | 204, messages cascade |
| V5 | Empty list | `items: []`, `total: 0` |

### Platform

| ID | Case | Expected |
| --- | --- | --- |
| P1 | Error envelope + `request_id` + `X-Request-ID` on every error | Assert |
| P2 | Invalid inbound request ID replaced; valid echoed | Assert |
| P3 | 500 has no stack/SQL/provider payload; log has stack | Assert |
| P4 | CORS allowed/disallowed origin | ACAO present/absent |
| P5 | Security headers on success and error | Assert |
| P6 | Unknown route / wrong method / malformed JSON | 404 / 405 / 400 envelope |
| P7 | DB unavailable / readiness DB down / embedding model not loaded or mismatched | 503 / `/ready` 503 / `/ready` 503 with `embeddingModel` detail |
| P8 | No secrets/JWTs/signed URLs/document text in captured logs | Assert |
| P9 | OpenAPI documents error responses and models | Assert |

## 12. Resolved interpretations and open decisions

### Resolved in this contract

| # | Topic | Resolution |
| --- | --- | --- |
| R1 | Delete during ingestion | 202 `{documentId, status:"deleting"}`; synchronous completion returns 204. |
| R2 | Download endpoint | `GET /documents/{id}/download-url`; only `ready`; 60-second attachment URL. |
| R3 | Direct client table access | None; `authenticated`/`anon` have no application table grants. |
| R4 | Message status/model/usage | Explicit `answer_status`, `model`, `input_tokens`, `output_tokens`, `total_tokens` columns. |
| R5 | Scanned PDF stage | Ingestion-time failure, not upload 4xx. |
| R6 | `documentIds` semantics | Per-turn filter, max 20, not persisted. |
| R7 | Chat 502 persistence | Nothing persisted. |
| R8 | Blocked answer | 200 with fixed message, citations `[]`, assistant message persisted. |
| R9 | Worker claim mechanism | Narrow RLS policies plus `SKIP LOCKED`; no `SECURITY DEFINER` (D1). |
| R10 | Retrieval document filter | `uuid[]` parameter with null/empty semantics. |
| R11 | Provider 429 | 503 `generation_unavailable` with `Retry-After` (D10). |
| R12 | Error envelope casing | `request_id` snake_case; all other fields camelCase. |
| R13 | 403 | Reserved; no v1 ownership path uses it. |
| R14 | Duplicate failed document | 409 with existing ID; client offers retry. |
| R15 | Download of failed document | 409 `document_not_ready`; only ready documents download. |

### Open

| # | Decision / risk | Owner | Needed before |
| --- | --- | --- | --- |
| O1 | Exact `GEMINI_MODEL` available to the key. | PM / backend | Generation implementation. |
| O15 | Direct PostgREST SELECT as a future read path. | Architect | Future ADR. |
| O19 | Chat idempotency key. | Backend / frontend | Chat hardening. |
| API1 | `application/octet-stream` rejection may break some browsers for DOCX. | Frontend / backend | Upload UX. |
| API2 | Chat turns to the same conversation are serialized only at persistence, not during generation. | Backend | Concurrency hardening. |
| API3 | In-process rate limits reset on restart and are per instance. | PM / backend | Multi-instance. |
| API4 | No malware scanning; trusted users/private beta assumption. | Security | Public deployment. |
| API5 | Proxy body limits must be configured above app limits. | DevOps | Deployment. |
| API6 | OpenAPI exposure in production. | PM / backend | Deployment. |

No route, middleware, schema, rate limiter, or test in this document exists. The contract is **Proposed** and must be verified against the implementation.

## Task 10 - Answer-generation endpoint (implemented)

`POST /api/v1/answers` (Bearer) is a generation-only endpoint added in Task 10. It reuses Task 9 retrieval and must not be confused with the still-unimplemented `/chat` contract, which additionally persists conversations and messages.

Request: `{"question": string (1-2000 chars), "documentIds"?: UUID[] (max 20, deduplicated)}`; unknown fields are rejected. Success `200` with `answer`, `citations`, `insufficientEvidence`, `answerGenerated`, `model`, `requestId`, `usage`, `contextTokens`, `attempts`, `latencyMs`. Citation objects contain `citationId`, `documentId`, `chunkId`, `documentName`, `chunkIndex`, `pageStart`, `pageEnd`, `section`, `snippet`, `score`, `contentHash`, `sourceAvailable`.

Errors: `401 unauthorized`, `422 validation_error`, `500 generation_configuration_error`, `502 generation_failed` / `generation_invalid_citation`, `503 generation_unavailable` (with `Retry-After: 5`), `504 generation_timeout`. No raw prompt, retrieved document text, API key, or provider exception is returned. Real Gemini behavior is NOT VERIFIED.
