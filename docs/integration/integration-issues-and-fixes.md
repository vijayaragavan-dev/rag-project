# Integration Issues and Fixes (Task 12B)

## 1. Fake Auth CORS preflight failure

- Symptom: browser sign-in failed with `Failed to fetch`; console reported `x-supabase-api-version` missing from `Access-Control-Allow-Headers`.
- Root cause: the local fake GoTrue/JWKS server in the harness did not allow all headers sent by Supabase JS.
- Fix: added `x-supabase-api-version` to allowed headers in `backend/local_integration_harness.py`.
- Verification: sign-in succeeded and protected route rendered.

## 2. Missing auth users in isolated database

- Symptom: first upload returned `503 database_unavailable`; backend log showed `document_insert_failed` / `IntegrityError`.
- Root cause: the new isolated database had an empty `auth.users` table; the JWT subject referenced a synthetic user not present in the database.
- Fix: seeded two uuid5-derived synthetic users with the admin DSN. No source change; no destructive operation.
- Verification: subsequent upload returned 201 and created a pending document.

## 3. Harness database state access at build time

- Symptom: harness failed at startup with `AttributeError: 'State' object has no attribute 'database'`.
- Root cause: `app.state.database` is created in the FastAPI lifespan, not during `create_app()`.
- Fix: local ingest helper accepts `Request` and reads `request.app.state.database` at call time.
- Verification: local ingestion succeeded.

## 4. Repeated MiniLM model initialization (real performance defect)

- Symptom: backend logs showed "Loading SentenceTransformer model..." on every retrieval/answer request.
- Root cause: `SentenceTransformerEncoder.encode()` constructed a new `SentenceTransformer` on every call, defeating `EmbeddingService`'s encoder cache.
- Fix: `app/rag/embeddings/service.py` now creates the model once per encoder instance on first encode and reuses it. Regression test added in `tests/unit/test_embeddings.py`.
- Verification: backend suite 393 passed, 1 skipped; gates exit 0. After the fix, a single encoder instance reuses the model.

## 5. Upload does not auto-trigger ingestion

- Observation: upload creates a `pending` document; no background task claims it in the production app.
- Cause: Task 5 deliberately left ingestion scheduling to a future milestone; Task 7/8 implemented the ingestion service but did not wire it to upload.
- Mitigation: harness-only `/api/v1/local/ingest/{id}` route invoked the real ingestion service. No production route was added.
- Limitation: a real deployment needs ingestion scheduling before documents move automatically from `pending` to `ready`.

## 6. Download navigation with fake URL

- Observation: clicking Download navigated to `storage.test.local` (Chrome error page).
- Cause: FakeStorage returns a placeholder URL with an unreachable host; the browser anchor used it as designed.
- Impact: none on production code. No real Storage request was made and no URL was logged or persisted.

## 7. Background process lifetime

- Observation: background shell wrappers terminated after their 600 s limit (SIGTERM).
- Cause: execution harness limit, not application failure.
- Mitigation: documented startup commands; future runs should use a long-lived terminal.

## 8. No changes made

- No database migration was modified.
- No production API contract was changed.
- No authentication or RLS control was weakened.
- No frontend source was modified during Task 12B.
