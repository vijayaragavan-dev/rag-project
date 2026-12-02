# Task 12C Release Readiness Assessment

## Classification

**LOCALLY VERIFIED — RELEASE CANDIDATE WITH CONDITIONS.**

The complete system is verified locally with real frontend, backend, PostgreSQL/pgvector, real document processing/embeddings/retrieval, and mocked external providers. It is not production-verified.

## 1. Completed hardening

- Security: refresh-once-retry with single-flight refresh, JWT controls intact, two-user isolation intact, secret/error/log redaction intact.
- Lifecycle: automatic bounded ingestion after upload, deduplication, state re-check on deletion, startup recovery, bounded retries through existing attempt limits.
- RAG: synthetic evaluation with real embeddings/retrieval and mocked generation; recall@8=1.0, precision@8=1.0 on the labeled synthetic fixture, citation validity true, insufficient-evidence correctness true, cross-user isolation true.
- Reliability: model reuse defect fixed; failure paths tested.
- Performance/accessibility: measured local timings; responsive checks at 375/768/1280/1440; DOM-level accessibility checks; reduced-motion support.

## 2. Conditions before production release

1. **Live Supabase verification** — apply migrations with separate approval, verify RLS, roles, policies, JWKS issuer/audience, Storage private bucket and signed URL behavior.
2. **Gemini verification** — verify `GEMINI_MODEL` availability against an authorized key, run one grounded smoke test and an injection probe. No live call occurred here.
3. **Rate limiting decision** — `/api/v1/answers` has no per-user throttle (QA F2). Decide/implement production abuse control or explicitly accept the risk with provider quota monitoring.
4. **Durable ingestion** — in-process scheduler is correct for one instance; multi-instance deployment requires a durable queue and shared claim mechanism.
5. **Session storage** — AUTH4 (`localStorage` token exposure) remains an accepted v1 risk; consider an httpOnly cookie/BFF design after security review.
6. **Accessibility** — complete screen-reader audit and Lighthouse run before a formal accessibility claim.

## 3. Preserved evidence

Tasks 1–12B implementation and test evidence, historical migration evidence, and `task8_debug.log` remain intact. No live external operation occurred.

## 4. Files created/modified in Task 12C

Created: six `docs/hardening/*.md` reports and `docs/hardening/performance-probe.json`, `docs/hardening/rag-evaluation.json`, plus new tests/harness code listed below.

Modified:
- `frontend/src/services/api/client.ts`, `frontend/src/features/auth/AuthProvider.tsx`, `frontend/src/tests/api-client.test.ts`.
- `backend/app/services/ingestion.py`, `backend/app/db/repositories/documents.py`, `backend/app/storage/port.py`, `backend/app/storage/supabase_storage.py`, `backend/app/api/routes/documents.py`, `backend/app/main.py`, `backend/app/rag/embeddings/service.py`, `backend/tests/fixtures/storage.py`, several integration tests.
- `docs/progress.md`, `report.txt`.

## 5. Final decision

Accept Task 12C as **COMPLETE for locally verified scope**. Do not claim production readiness until the conditions above are satisfied. Do not start deployment or Task 13.
