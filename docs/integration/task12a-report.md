# Task 12A Report — End-to-End Integration Preparation

**Status: COMPLETE.** Inspection and documentation only; no integration execution, source change, or live-provider call.

## 1. Frontend/backend compatibility

| Area | Frontend reference | Backend reference | Verdict |
| --- | --- | --- | --- |
| Base URL | `src/services/api/client.ts` uses `VITE_API_BASE_URL`, default `http://localhost:8000` | `backend/app/main.py` mounts `/api/v1` routes; uvicorn local port 8000 | Compatible |
| CORS | Browser origin `http://localhost:5173` from `frontend/.env.example` | `cors_origins=["http://localhost:5173"]`, credentials false; methods GET/POST/DELETE/OPTIONS; headers Authorization, Content-Type, X-Request-ID; exposed X-Request-ID, Retry-After, Location in `main.py` | Compatible; no PATCH/PUT endpoints exist |
| Auth | `features/auth/supabase.ts` + `AuthProvider.tsx` use Supabase publishable key and Bearer token | `app/auth/verifier.py` verifies JWT via JWKS (RS256/ES256) with issuer derived from `SUPABASE_URL`, audience `authenticated`, UUID `sub` | Compatible in design; requires matching local project URL/key configuration; live behavior NOT VERIFIED |
| Upload | `UploadPanel.tsx` sends FormData field `file`, max 20 MiB, pdf/docx/txt | `app/api/routes/documents.py` `UploadFile = File()`, `DocumentService.create` validates filename/MIME/size/hash/duplicate | Compatible |
| Status | `useDocuments.ts` polls every 4 s, max 30 polls | `DocumentResponse.status` pending/processing/ready/failed/deleting | Compatible; deleting hidden from list/get |
| Retrieval | `services/api/answers.ts` POSTs `{question, documentIds?}` to `/retrieval` | `app/api/routes/retrieval.py` + `RetrievalRequest` camel alias | Compatible |
| Answers | Same client POSTs to `/answers`; `AnswerResponse` typed | `app/api/routes/answers.py` + `schemas/answers.py` | Compatible |
| Citations | `AnswerView.tsx` links only `[S<n>]` present in `citations` | `app/rag/generation/citations.py` validates labels against current retrieval result | Compatible |
| Errors | `ApiError` reads `error.code/message/details/request_id` including snake_case | `app/core/errors.py` envelope + validation details | Compatible; fixed in Task 11B |
| Download | `documentsApi.downloadUrl()` then temporary anchor | `/documents/{id}/download-url` returns `{url, expiresAt}` with `Cache-Control: no-store` | Compatible; real signed URL NOT VERIFIED |

## 2. Discrepancies (reported, not changed)

1. `docs/architecture/api-contracts.md` documents `POST /api/v1/chat` with conversation/message persistence; implementation has only `POST /api/v1/answers` (generation-only) and no conversation UI.
2. Upload-time magic-byte/container checks in the contract actually run in the Task 7 ingestion pipeline; upload enforces extension/MIME/size/hash/duplicate only.
3. `upload_too_large` message wording differs from the catalog.
4. Rate-limit settings in `AGENTS.md` are not implemented (QA F2 deferral).
5. `AGENTS.md` §2 remains stale relative to Tasks 1–10.
6. Frontend 401 refresh-once-retry is documented but not implemented; current behavior signs out on 401.
7. No live Supabase/Gemini/Storage verification exists; all evidence is local or mocked.

## 3. Disposable environment readiness

- `rag-task5-postgres` (pgvector/pgvector:pg17) is running on `127.0.0.1:15432`; read-only probe showed pgvector 0.8.7, 4 public tables, 16 public RLS policies, 0 storage policies, private `documents` bucket, 2 synthetic users, 0 documents/chunks.
- No `.env` files exist. Local DSNs remain process-local from earlier tasks.
- Git absent; not initialized.
- Existing test fixtures and evidence reused; nothing was reset or deleted.
- Verdict: local environment ready for disposable integration; live environment unauthorized.

## 4. Synthetic dataset

Generated in `docs/integration/test-data/` by `generate_fixtures.py`:

- `short-policy.pdf` (two pages), `short-policy.docx` (headings/table), `short-policy.txt`, `invalid.exe`, `questions.json` (four questions, expected passages, one insufficient-evidence case).
- Synthetic only; not a retrieval-quality benchmark.

## 5. Test plans

- `e2e-test-matrix.md`: auth, document, RAG, answer, and security scenarios with existing coverage and new requirements.
- `security-test-plan.md`: isolation, Storage, prompt injection, citation integrity, secret leakage.

## 6. Required dependencies and blockers

Required for Task 12B: disposable DSNs, local test users, fake JWKS/session, FakeStorage, fake Gemini adapter, uvicorn + Vite processes.

Blockers for live verification: no authorized Supabase project/credentials, no Gemini key, no real Storage verification, no refresh-once-retry implementation, Git not initialized. None block mocked local integration.

## 7. Files created/modified

Created: five documents under `docs/integration/` plus `docs/integration/test-data/generate_fixtures.py`, PDF/DOCX/TXT/invalid fixtures and `questions.json`. Modified: `docs/progress.md`.

No backend source, frontend source, database migration, Supabase object, `.env`, or deployment was modified. No live integration or provider call occurred.

## 8. Final acceptance

Task 12A acceptance criteria — inspection, compatibility audit, disposable environment readiness, test scenarios, synthetic data, automation strategy, and documentation — are satisfied. **COMPLETE.**
