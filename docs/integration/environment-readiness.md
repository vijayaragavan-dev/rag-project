# Environment Readiness (Task 12A)

**Inspection only. No environment was created, reset, or destroyed.**

## 1. Repository and version control

- `git rev-parse --is-inside-work-tree` → `fatal: not a git repository` (exit 128). `.git` is absent.
- Git was not initialized, consistent with the authorization boundary.
- No existing report, test evidence, migration, backend source, or frontend source was modified by Task 12A.

## 2. Local database readiness

`docker ps -a` inspected:

| Container | Image | Status | Ports |
| --- | --- | --- | --- |
| `rag-task5-postgres` | `pgvector/pgvector:pg17` | Up | `127.0.0.1:15432 -> 5432/tcp` |
| `rag-task2-postgres` | `postgres:17` | Exited | `55432 -> 5432/tcp` |
| others | unrelated images | Exited | — |

Read-only probe of `rag-task5-postgres` / database `knowledge`:

| Check | Result |
| --- | --- |
| pgvector extension | `0.8.7` |
| public tables | 4 |
| public RLS policies | 16 |
| storage policies | 0 (ADR 0003) |
| `documents` bucket | present, `public=false` |
| documents rows | 0 |
| chunk rows | 0 |
| auth users | 2 (synthetic from prior tests) |

Conclusion: the disposable database can safely support additional integration tests if the same local-only DSNs are used and only test rows are inserted/deleted. Do **not** use `rag-task2-postgres`; it is stopped and belongs to an earlier task.

## 3. Environment variables and secrets

- No `.env` file exists anywhere in the workspace.
- `backend/.env.example`, `frontend/.env.example` contain placeholders only.
- Local DSN passwords used in earlier tasks remain process-local and were not written to files or reports.
- Frontend public env names: `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.
- Backend requires `SUPABASE_URL` in staging/production and derives JWKS/issuer from it; test mode may use local generated keys.

## 4. Tooling readiness

- Python 3.13 / uv 0.13.10; backend `uv.lock` present.
- Node 22.20.0 / npm 10.9.3; `frontend/package-lock.json` present; `npm audit` 0 vulnerabilities.
- Docker Desktop running; pgvector image available locally.
- Context7 and Playwright MCP were available in earlier tasks; no new MCP configuration was created.
- Figma MCP was available but no Figma file was required for this task.

## 5. Existing verification evidence

- Backend Tasks 1–10: `report.txt`, `docs/progress.md`.
- Migration/zero-policy harness: `docs/test-evidence/task4-zero-policy/`.
- Earlier migration evidence: `docs/test-evidence/m1-migration-apply/`.
- Frontend build/tests/browser inspection: `docs/frontend/testing-report.md`, screenshots in `docs/frontend/`.

## 6. Readiness verdict

**LOCAL ENVIRONMENT READY for Task 12B preparation/execution using disposable infrastructure and mocks.**

**LIVE ENVIRONMENT NOT READY / NOT AUTHORIZED:** no live Supabase project, no Storage bucket operations, no Gemini key, no production database, and no deployment.
