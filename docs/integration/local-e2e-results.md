# Local End-to-End Integration Results (Task 12B)

**Status: executed with real local frontend, backend and PostgreSQL; external services mocked.**

## 1. Environment

- Isolated database container: `rag-task12b-postgres`, image `pgvector/pgvector:pg17`, port `127.0.0.1:15433`, database `integration`. Created fresh for this task; the shared `rag-task5-postgres` container was not modified.
- Migrations: stubs + all eight project migrations applied through `psql --single-transaction`; pgvector 0.8.7; four public tables; 16 public RLS policies; zero Storage policies; private `documents` bucket.
- Synthetic users seeded with uuid5 identities for `local-a@example.com` and `local-b@example.com`; no production identity used.
- Backend harness: `backend/local_integration_harness.py` started the real FastAPI app on port 8000 plus a minimal local Supabase-compatible Auth/JWKS server on port 8091.
- Frontend: Vite dev server on port 5173 with `VITE_API_BASE_URL=http://127.0.0.1:8000`, `VITE_SUPABASE_URL=http://127.0.0.1:8091`, placeholder publishable key.

## 2. Startup commands used

```sh
# backend (process-level env only; no .env file)
cd backend
TEST_DATABASE_URL='postgresql+asyncpg://app_user:<local-only>@127.0.0.1:15433/integration' \
TEST_ADMIN_DATABASE_URL='postgresql+asyncpg://postgres:<local-only>@127.0.0.1:15433/integration' \
TEST_WORKER_DATABASE_URL='postgresql+asyncpg://app_worker:<local-only>@127.0.0.1:15433/integration' \
uv run python local_integration_harness.py

# frontend
cd frontend
VITE_API_BASE_URL=http://127.0.0.1:8000 \
VITE_SUPABASE_URL=http://127.0.0.1:8091 \
VITE_SUPABASE_PUBLISHABLE_KEY=sb_publishable_local_task12b \
npm run dev -- --host 127.0.0.1 --port 5173
```

Stop both with Ctrl+C in their terminals. Background shell wrappers in this execution timed out after 600 s; future runs should use a long-lived terminal.

## 3. Executed workflow

1. `GET /health` → `{"status":"ok"}`. `GET /ready` → `{"status":"ready","checks":{"database":"ok"}}`. Local JWKS returned one key.
2. Browser sign-in with `local-a@example.com` / local password succeeded through the fake GoTrue endpoint; protected `/documents` route rendered. Session restoration was confirmed by reload during browser navigation.
3. Drag-and-drop upload of `short-policy.pdf` through the real React upload panel produced a 201 and `Location`; the document appeared as `pending`.
4. Real local ingestion (real PyMuPDF extraction, cleaning, chunking, real MiniLM embeddings, real pgvector persistence) via the harness-only `/api/v1/local/ingest/{id}` route produced `status=ready`, `chunks=2`.
5. Database inspection confirmed two chunks with `vector_dims(embedding)=384`, pinned model/revision, token counts 44 and 23, page references 1 and 2.
6. Browser asked "How long are customer records retained?"; real retrieval ran, the fake Gemini generator received grounded context, and the React answer view displayed a grounded answer with a validated `[S1]` citation and source panel.
7. Insufficient-evidence question ("What is the holiday policy?") returned `200`, fixed message, `answerGenerated=false`, no citations, and no Gemini call.
8. Invalid-citation question returned `502 generation_invalid_citation` with the standard envelope and `requestId`.
9. Duplicate upload of the same PDF returned `409 duplicate_document` and was rendered in the UI.
10. `invalid.exe` was rejected client-side before any request.
11. A synthetic prompt-injection TXT was uploaded and ingested; asking a grounded question produced a cited answer with no system-prompt leakage.
12. Document deletion through the confirmation dialog removed the injection document; the browser list refreshed and showed the toast.
13. Sign-out redirected to `/sign-in`.

## 4. Exact verification commands and results

| Command | Result |
| --- | --- |
| `uv run pytest -q` (backend, isolated DSNs) | 393 passed, 1 skipped, exit 0 |
| `uv run ruff check .` | All checks passed, exit 0 |
| `uv run ruff format --check .` | 102 files formatted, exit 0 |
| `uv run mypy app` | Success, 61 source files, exit 0 |
| `npm run test -- --reporter=dot` | 5 files, 19 tests passed, exit 0 |
| `npm run lint` | exit 0 |
| `npm run format:check` | exit 0 |
| `npm run typecheck` | exit 0 |
| `npm run build` | built in 8.31s, exit 0 |
| `npm audit` | 0 vulnerabilities, exit 0 |

## 5. Notes

- Mocked: Supabase Auth/JWKS, Storage, Gemini. Real: FastAPI routes, dependencies, RLS, document processing, MiniLM embeddings, pgvector persistence, retrieval, citation validation, React rendering.
- The fake generator's "2 attempts" on the first answer reflects the stricter citation retry path; the final answer and citation were valid.
- No live Supabase, Gemini, or deployment operation occurred.
