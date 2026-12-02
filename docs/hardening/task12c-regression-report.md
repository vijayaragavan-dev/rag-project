# Task 12C.5 — Full Regression Report

## 1. Commands and exact results

| Command | Result | Exit |
| --- | --- | --- |
| Backend `uv run ruff check .` | All checks passed | 0 |
| Backend `uv run ruff format --check .` | 105 files already formatted | 0 |
| Backend `uv run mypy app` | Success, 61 source files | 0 |
| Backend `uv run pytest -q` (isolated DSNs) | 396 passed, 1 skipped | 0 |
| Backend `uv run pytest -q` (no DB env vars) | 366 passed, 31 skipped | 0 |
| Frontend `npm run test -- --reporter=dot` | 5 files, 21 tests passed | 0 |
| Frontend `npm run lint` | passed | 0 |
| Frontend `npm run format:check` | all files formatted | 0 |
| Frontend `npm run typecheck` | passed | 0 |
| Frontend `npm run build` | built in 7.14s | 0 |
| `npm audit` | 0 vulnerabilities | 0 |
| `npm audit --omit=dev` | 0 vulnerabilities (Task 11B evidence) | 0 |
| RAG evaluation test | 1 passed | 0 |
| Ingestion scheduler tests | 2 passed | 0 |

## 2. Coverage summary

- Tasks 1–10 backend suites: auth, database, documents, storage, processing, embeddings, retrieval, generation, cross-task flow.
- Task 11B frontend suites: API client, auth/protected routes, documents, answers/citations, responsive navigation.
- Task 12C additions: refresh-once-retry, automatic ingestion scheduling, startup recovery, model reuse, synthetic RAG evaluation.
- Browser checks in Task 12B/12C.4: sign-in, upload, processing, answer, citations, deletion, sign-out, 4 viewports, keyboard focus, reduced motion.

## 3. No regressions observed

All previously passing workflows remained green after the Task 12C changes. Historical evidence files under `docs/test-evidence/`, `report.txt`, and earlier docs were preserved. The shared `rag-task5-postgres` and `rag-task2-postgres` containers were not reset or modified; all destructive/test writes used `rag-task12b-postgres`.

## 4. Environment safety

No `.env` file exists. No live Supabase, Storage, Gemini, or production credential was used. Git was not initialized. `task8_debug.log` was not deleted.
