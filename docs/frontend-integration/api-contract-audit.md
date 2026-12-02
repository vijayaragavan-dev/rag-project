# Backend API Contract Audit — source of truth for frontend integration

**Status: Task 11A checkpoint. Audited 2026-12-02 against the actual implementation in `backend/app/`.**

This document is derived from route definitions, Pydantic schemas, dependencies, and services, not from the proposed architecture alone. Where the existing documentation differs from the implementation, the discrepancy is recorded in §8. No backend code was changed.

## 1. Common conventions (verified)

- Base path for application endpoints: `/api/v1` (registered in `app/main.py`).
- Unversioned probes: `GET /health`, `GET /ready`.
- Authentication for every `/api/v1/*` endpoint: `Authorization: Bearer <access_token>` exactly once. The token is verified by `app/auth/deps.py`; `user_id` is derived only from the verified JWT `sub`. Client-supplied user IDs are never authoritative.
- 401 responses include `WWW-Authenticate: Bearer`. Codes: `unauthorized` (missing/malformed header), `invalid_token` (signature/claims/algorithm), `token_expired`, `auth_unavailable` (503, keys unavailable).
- Standard error envelope (`app/core/errors.py`):
  ```json
  {"error": {"code": "string", "message": "string", "details": null, "request_id": "uuid"}}
  ```
  `X-Request-ID` is echoed on every response and matches `error.request_id`.
- Validation errors use code `validation_error` (422) with `details.fields: [{field,type,message}]`.
- `Cache-Control: no-store` is applied to all `/api/v1/*` responses by `SecurityHeadersMiddleware`; `/health` remains cacheable, `/ready` sets `no-store` explicitly.
- CORS (`app/main.py`): origins from `CORS_ORIGINS` (default `http://localhost:5173`), `allow_credentials=false`, methods `GET, POST, DELETE, OPTIONS`, allowed headers `Authorization, Content-Type, <request-id>`, exposed headers `X-Request-ID, Retry-After, Location`. There is no `PATCH`/`PUT` allowance because no such endpoints exist.
- All application responses are JSON; upload is `multipart/form-data`.

## 2. `GET /health`

- Auth: none.
- Request: none.
- Response 200: `{"status":"ok"}` (`HealthResponse`, `extra="forbid"`, `status` literal `ok`).
- Errors: no dependency checks; unhandled failures use the standard 500 `internal_error` envelope.
- Frontend: suitable for a public status probe, not for readiness gating.

## 3. `GET /ready`

- Auth: none.
- Request: none.
- Response 200: `{"status":"ready","checks":{"database":"ok"}}`; `Cache-Control: no-store`.
- Response 503: `not_ready`, `details.checks.database` is `not_configured` (no `DATABASE_URL`) or `unavailable` (probe failed/timed out). No host, DSN, or driver text is returned.
- Frontend: deployment/ops probe only. Do not treat `/ready` as a user-facing data endpoint.

## 4. Document endpoints

All require Bearer auth and a configured Storage adapter; otherwise `503 storage_unavailable`.

### 4.1 `POST /api/v1/documents` — upload

- Content-Type: `multipart/form-data` with one field named `file`.
- File constraints (verified in `UploadValidation` and `DocumentService.create`):
  - filename NFC-normalized, path components/control characters stripped, 1–255 chars;
  - extension lowercased and one of `pdf`, `docx`, `txt`;
  - declared MIME must equal the canonical MIME for the extension (`application/pdf`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `text/plain`);
  - non-empty; maximum `MAX_UPLOAD_MB` (default 20 MiB);
  - SHA-256 of raw bytes used for duplicate detection.
- Response 201: `Document` object (fields below) plus `Location: /api/v1/documents/{id}`.
- Errors: `401 unauthorized`; `413 upload_too_large`; `415 unsupported_media_type`; `422 validation_error` (empty filename) or `empty_document`; `409 duplicate_document` with `details: {documentId, status}`; `503 storage_unavailable` / `database_unavailable`.
- Frontend: send the file under field name `file`; do not send `user_id`. Reject unsupported extensions client-side but still handle server 415/413/409. The returned document starts at `status: pending`; poll list/get for terminal status.

### 4.2 `GET /api/v1/documents` — list

- Query: `limit` 1–100 (default 20), `offset` 0–10,000 (default 0), optional `status` one of `pending|processing|ready|failed` (`deleting` is rejected 422).
- Response 200: `{"items": Document[], "total": int, "limit": int, "offset": int}`. Only the caller's rows, excluding `deleting`, ordered `created_at DESC, id DESC`.
- Errors: `401`, `422 validation_error`, `503 database_unavailable`.
- Frontend: fixed ordering; use `offset/limit` paging. `total` is the filtered count for the current user.

### 4.3 `GET /api/v1/documents/{id}`

- Path: UUID string; malformed UUID → `422 validation_error`.
- Response 200: `Document`. Absent, cross-user, or `deleting` → `404 document_not_found` (same message).
- Frontend: use 404 for both missing and cross-user; do not infer ownership from a different status.

### 4.4 `DELETE /api/v1/documents/{id}`

- Response 204 (empty) when deletion completed synchronously; `202 {"documentId": uuid, "status":"deleting"}` when already/recently deleting.
- Cross-user or absent → `404 document_not_found`. Storage failure → `503 storage_cleanup_pending` with `Retry-After: 5`; citations in messages are redacted before storage deletion.
- Frontend: treat 204 and 202 as success; 202 means cleanup is still pending. Allow retry after 5 seconds; do not assume atomic cross-system deletion.

### 4.5 `POST /api/v1/documents/{id}/retry`

- Response 202 with `Document` at `pending`. Only `failed` documents with `ingestionAttempts < 3` can be retried.
- Errors: `404 document_not_found`; `409 document_not_retryable` with `details.status`; `409 retry_limit_reached` with `details.ingestionAttempts`, `details.maxAttempts`; `503`.

### 4.6 `GET /api/v1/documents/{id}/download-url`

- Response 200: `{"url": string, "expiresAt": ISO-8601 datetime string}`; `Cache-Control: no-store`.
- Only `ready` documents. Absent/cross-user/`deleting` → `404`; `pending|processing|failed` → `409 document_not_ready` with `details.status`; provider failure → `503 storage_unavailable`.
- The URL is a 60-second signed bearer capability (`SIGNED_URL_TTL_SECONDS`) with attachment disposition. No client Storage policy exists (ADR 0003).

### 4.7 `Document` response shape (camelCase)

```json
{
  "id": "uuid", "filename": "policy.pdf", "mimeType": "application/pdf",
  "sizeBytes": 184320, "pageCount": 12 | null,
  "status": "pending|processing|ready|failed|deleting",
  "errorCode": null, "errorMessage": null,
  "ingestionAttempts": 0, "chunkCount": 0,
  "createdAt": "2026-...Z", "updatedAt": "2026-...Z"
}
```

`storagePath`, `contentHash`, `userId`, and `metadata` are never returned. `pageCount` is null for DOCX/TXT. `errorCode`/`errorMessage` are non-null only when `status=failed`.

## 5. `POST /api/v1/retrieval`

- Auth: required. Reuses Task 9 `RetrievalService`.
- Request (`RetrievalRequest`, `extra="forbid"`): `{"question": string (1-2000 chars), "documentIds"?: UUID[] (max 20)}`.
- Response 200:
  ```json
  {
    "question": "...",
    "chunks": [{"citationId":"S1","chunkId":"uuid","documentId":"uuid","documentName":"policy.pdf",
                "chunkIndex":0,"content":"...","tokenCount":3,"pageStart":1,"pageEnd":1,
                "section":"Retention","score":0.8123,"contentHash":"...","sourceAvailable":true}],
    "context": "[S1] ...",
    "contextTokens": 24,
    "chunksFound": 2,
    "topK": 8,
    "minSimilarity": 0.30,
    "insufficientEvidence": false,
    "answerGenerated": false
  }
  ```
- Validation/errors: `401`; `422 validation_error` (empty question) / `question_too_long`; `503 embedding_unavailable` (model failure or dimension mismatch); `503 retrieval_failed` (DB failure); generic `503` if the service is not wired.
- Behavior: retrieval is user-scoped; document filters are applied before `LIMIT`; top-k and similarity threshold come from server settings. Empty/weak results return `insufficientEvidence: true`. **No natural-language answer is generated.**

## 6. `POST /api/v1/answers`

- Auth: required. Reuses the exact Task 9 retrieval service; no client context is accepted.
- Request: `{"question": string (1-2000 chars), "documentIds"?: UUID[] (max 20)}`, `extra="forbid"`.
- Response 200:
  ```json
  {
    "answer": "... [S1]",
    "citations": [{"citationId":"S1","documentId":"uuid","chunkId":"uuid","documentName":"policy.pdf",
                   "chunkIndex":0,"pageStart":1,"pageEnd":1,"section":"Retention",
                   "snippet":"...","score":0.9,"contentHash":"...","sourceAvailable":true}],
    "insufficientEvidence": false, "answerGenerated": true,
    "model": "gemini-3.8-flash", "requestId": "uuid",
    "usage": {"inputTokens":100,"outputTokens":20,"totalTokens":120},
    "contextTokens": 40, "attempts": 1, "latencyMs": 12
  }
  ```
- Insufficient evidence: `200` with fixed answer text, `insufficientEvidence: true`, `answerGenerated: false`, `citations: []`, `model: null`, null usage. No Gemini call is made. A model-declared insufficient answer is also handled this way (QA F1 fix).
- Errors: `401`; `422 validation_error`; `500 generation_configuration_error`; `502 generation_failed`; `502 generation_invalid_citation` (after one stricter retry); `503 generation_unavailable` with `Retry-After: 5`; `504 generation_timeout`. If no `GEMINI_API_KEY` is configured, returns `503 generation_unavailable` while `/health` and retrieval still work.
- Citations are validated against the current retrieval result before return; unknown `[S<n>]` labels fail closed.
- This is a generation-only endpoint. The architecture's `/chat` conversation/message persistence contract is **not implemented**.

## 7. Frontend integration notes

- Use `@supabase/supabase-js` for Auth only; attach `Authorization: Bearer <access_token>` to every `/api/v1/*` call. On 401, refresh once and retry once, then sign out.
- Do not send `userId`, `user_id`, or any ownership field from the client.
- Poll document status after upload; there is no push channel.
- Download by requesting `/download-url`, then navigating/window-opening the short-lived URL. Never persist or log it.
- Citations must be rendered from the `citations` array with their original metadata; never fabricate page numbers or filenames.

## 8. Contract discrepancies (reported, not changed)

1. **`/chat` vs `/answers`:** `docs/architecture/api-contracts.md` lists `POST /api/v1/chat` with conversation persistence, history, and `conversationId`/message IDs. The implementation has no `/chat`; Task 10 added `POST /api/v1/answers` generation-only. Frontend must target `/answers` and must not assume conversation persistence.
2. **Upload validation depth:** the contract describes magic-byte/container checks at upload time. The actual upload endpoint enforces extension, declared MIME, filename, size, hash, and duplicate only. Deep PDF/DOCX/TXT structural checks live in the Task 7 ingestion pipeline and surface later as document `status=failed` with an `errorCode`, not as an upload 4xx.
3. **Upload error message:** the catalog says `upload_too_large` message is "The file exceeds the 20 MiB limit."; implementation returns "The file exceeds the upload limit." while still using the configured 20 MiB default.
4. **Rate limiting:** `RATE_LIMIT_CHAT_PER_MINUTE` and upload limits are documented in `AGENTS.md`/architecture but are not implemented in settings or routes. QA F2 records the deferral decision.
5. **`AGENTS.md` §2 is stale:** it still says no authentication, RAG, or migration exists. The Task 1–10 report and `docs/progress.md` record the actual implemented state. This checkpoint does not rewrite `AGENTS.md` history.
6. **Unimplemented env keys from the documented union:** `MAX_JSON_BODY_BYTES`, `CHAT_REQUEST_TIMEOUT_SECONDS`, `PARSER_*`, `MAX_INGESTION_ATTEMPTS` (partially represented via `max_ingestion_attempts`), and rate-limit keys are not all present in the validated `Settings` model. The frontend must not rely on them.
