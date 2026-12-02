# End-to-End Test Matrix (Task 12A)

All rows are **planned**. Backend unit/integration rows marked "existing" were executed in Tasks 3–10; frontend/browser rows using mocks were executed in Task 11B. No live cross-boundary integration has been executed.

## A. Authentication

| ID | Scenario | Layers | Existing coverage | New E2E requirement |
| --- | --- | --- | --- | --- |
| A1 | Sign-in with valid test user | Browser + Supabase Auth mock | Frontend mocked AuthProvider tests | Use a local fake session/JWKS; assert protected route renders |
| A2 | Session restoration on reload | Browser | Task 11B fake session inspection | Confirm restored session attaches Bearer header |
| A3 | Protected route redirect when signed out | Browser | `frontend/src/tests/auth.test.tsx` | Repeat against local backend 401 semantics |
| A4 | Bearer token forwarding | Browser + API | `api-client.test.ts` | Capture backend request headers; no token in URL/body |
| A5 | Missing/expired token → 401 envelope | API + Browser | Task 3 A1–A4; frontend 401 test | Assert sign-out/redirect and `WWW-Authenticate` from backend |
| A6 | JWKS unavailable → 503 `auth_unavailable` | API | Task 3 | Verify frontend shows outage, not invalid-credential message |
| A7 | `user_id` in request body ignored/rejected | API | Task 3/5 | Send extra field to `/answers`; expect 422 |

## B. Document workflow

| ID | Scenario | Existing coverage | New E2E requirement |
| --- | --- | --- | --- |
| B1 | Upload `short-policy.pdf` (201 + Location) | Task 5/6 live tests | Browser upload → backend row pending → list |
| B2 | Upload DOCX and TXT | Task 7 unit fixtures | Browser upload of `short-policy.docx`, `short-policy.txt` |
| B3 | Reject `invalid.exe` client + server | Frontend upload validation test; backend 415 tests | Confirm both layers reject without a row |
| B4 | Duplicate content → 409 with existing ID | Task 5 live test | Browser shows actionable duplicate message |
| B5 | List/filter/paginate | Task 5 live test | Browser filter and next/previous controls |
| B6 | Processing status pending → ready | Task 7/8 live tests | Bounded polling stops at terminal status |
| B7 | Failed processing + retry | Task 5/7 live tests | Browser retry button sends `/retry`, clears error |
| B8 | Delete confirmation + 204/202 | Task 5/6 live tests | Browser dialog, row removal, cleanup state |
| B9 | Download URL (60 s, no-store) | Task 6 mocked provider test | Backend-issued URL only; never constructed in browser |

## C. RAG workflow

| ID | Scenario | Existing coverage | New E2E requirement |
| --- | --- | --- | --- |
| C1 | PDF page-by-page extraction | Task 7 unit | Confirm page metadata in chunks |
| C2 | DOCX headings/table extraction | Task 7 unit | Confirm section metadata |
| C3 | TXT UTF-8 decoding | Task 7 unit | Confirm deterministic chunks |
| C4 | 384-dim embeddings, pinned revision | Task 8 real model + live persistence | Confirm stored model/revision metadata |
| C5 | User-scoped vector retrieval | Task 9 live | Browser question as user A never returns user B chunks |
| C6 | Context construction with S-labels | Task 9/10 | Confirm `[S1]` maps to a returned chunk |
| C7 | Empty corpus → insufficient evidence | Task 9/10 | Browser answer shows fixed message and no citations |

## D. Answer generation

| ID | Scenario | Existing coverage | New E2E requirement |
| --- | --- | --- | --- |
| D1 | Grounded answer with valid citation | Task 10 mock tests + Task 11B browser mock | End-to-end with fake Gemini adapter and real retrieval |
| D2 | Unsupported claim / unknown `[S9]` | Task 10 citation tests | Assert 502 or stricter retry then safe fallback |
| D3 | Missing citation | Task 10 | Assert one retry then `generation_invalid_citation` |
| D4 | Insufficient evidence | Task 10 + frontend | No Gemini call; `answerGenerated=false` |
| D5 | Provider timeout / 429 / 5xx / quota | Task 10 adapter tests | Browser shows 503/504 safe envelope |
| D6 | Missing Gemini key | Task 10 | `/answers` 503 while retrieval still works |
| D7 | Model-declared insufficient answer | Task 10 QA F1 fix | 200 insufficient response, not 502 |

## E. Security

| ID | Scenario | Existing coverage | New E2E requirement |
| --- | --- | --- | --- |
| E1 | Two-user document isolation | Task 4/5/9/10 | Browser user B sees no user A document or citation |
| E2 | Unauthorized document access | Task 5 | 404 for get/delete/download/retry |
| E3 | Cross-user retrieval prevention | Task 9 | Higher-similarity B chunk never returned to A |
| E4 | Signed URL as bearer capability | Task 6 | No logs, no persistence, no client-side construction |
| E5 | Secret leakage scan | Task 3/6/10 | Grep browser bundle, logs, responses for keys/tokens |
| E6 | Prompt-injection document | Task 10 prompt tests | Mocked provider receives fenced untrusted context |
| E7 | No direct Storage/PostgREST calls | Task 11A architecture | Network log shows only `/api/v1/*` and Auth endpoints |

## Execution order for Task 12B

1. Backend-only integration suites with disposable DSNs.
2. API contract smoke (health/ready/auth/documents/retrieval/answers) with local fakes.
3. Browser auth and document workflows.
4. Browser RAG + answer workflows with mocked Gemini.
5. Two-user isolation and secret-leak checks.
6. Record results as executed vs mocked; do not claim live provider verification.
