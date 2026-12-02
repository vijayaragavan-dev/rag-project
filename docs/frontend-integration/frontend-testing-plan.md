# Frontend Integration Testing Plan (Task 11A)

**Status: plan only. Frontend tests cannot be executed until Task 11B creates the React application.**

Backend capabilities below are already implemented and locally verified (Tasks 1–10). Frontend test rows are future work and must not be reported as passing.

## 1. Test environment

- Unit/component: Vitest + jsdom + Testing Library (`@testing-library/react`, `user-event`, `jest-dom`).
- API layer: deterministic MSW-style or `vi.fn()` fetch mocks returning the exact JSON shapes in `api-contract-audit.md`. No live Supabase, Storage, Gemini, or Supabase database.
- E2E (future): local frontend dev server + local backend + disposable PostgreSQL; mock Gemini at the backend boundary. Never use production credentials.
- Accessibility: Testing Library accessible queries (`getByRole`, `getByLabelText`); manual keyboard/screen-reader checks.

## 2. Backend capabilities already implemented (verified locally)

| Capability | Backend evidence |
| --- | --- |
| JWT auth, 401 envelopes, user-derived identity | Task 3 API A1–A4 tests |
| Upload, list, get, retry, delete, download URL | Task 5/6 local integration suites |
| Zero client Storage policies, signed URLs | Task 4/6 local harness and mocked provider |
| Extraction, chunking, typed failures | Task 7 unit + status integration tests |
| 384-dim embeddings and persistence | Task 8 real-model unit test + live persistence test |
| User-scoped retrieval and citations | Task 9 live retrieval + synthetic evaluation |
| Grounded answers with validated citations | Task 10 mock-provider tests; no live Gemini |

## 3. Frontend test matrix (future Task 11B)

### Authentication and unauthorized access
- Sign-in success populates session and API client attaches the Bearer token.
- Missing/invalid session redirects to `/sign-in`.
- 401 from backend triggers exactly one `refreshSession()` and one retry; second 401 signs out.
- 503 `auth_unavailable` shows an outage banner without signing out.
- No token appears in DOM, console logs, URLs, or analytics mocks.

### Document upload and validation
- Accepts valid PDF/DOCX/TXT fixture; sends `FormData` field `file`; handles 201 + `Location`.
- Rejects unsupported extension, declared MIME mismatch, empty file, and >20 MiB client-side.
- 413/415/422/409 display the server's safe message; 409 offers navigation to existing document.
- Filename with path traversal is sanitized by backend; UI shows returned `filename`.
- Upload loading, success, and error states all render.

### Document listing and deletion
- Empty list shows empty state; populated list shows `total/limit/offset` pagination.
- Status filters send allowed values; `deleting` is rejected client-side.
- `pending`/`processing` rows are polled; polling stops at terminal status and on tab hide.
- Delete confirmation; 204 removes row; 202/503 `storage_cleanup_pending` shows cleanup state and retry after `Retry-After`.
- Cross-user/missing document (404) is treated as missing without exposing existence.

### Retrieval
- Valid question returns `chunks`, `context`, and `insufficientEvidence` fields; no answer is fabricated.
- Empty corpus produces `insufficientEvidence: true` and an empty `chunks` array.
- `documentIds` filter is sent correctly; >20 IDs is rejected client-side.
- 503 `embedding_unavailable`/`retrieval_failed` shows safe retry state.

### Grounded answer generation
- Successful answer renders `answer`, `answerGenerated: true`, citations, usage, and request ID.
- Insufficient-evidence response (both retrieval-empty and model-declared) renders fixed text with no citations and `answerGenerated: false`.
- 500/502/503/504 show safe error envelope and do not display provider text.
- Missing Gemini key (backend 503) shows a service-unavailable state while retrieval remains usable.
- No client-supplied `userId` or raw document context is sent.

### Citation integrity and rendering
- Every `[S<n>]` in the answer matches a returned citation; unknown labels render as plain text, never as a fabricated source.
- Citation chips show `documentName`, page range only when non-null, `section`, and server-built `snippet`.
- `sourceAvailable: false` disables download link.
- Download action first calls `/download-url`, then uses the returned URL; the URL is never stored or logged.
- Sanitized Markdown: no raw HTML, no images, unsafe links stripped.

### Backend unavailable and timeout scenarios
- Network failure, 500, 503, 504 show bounded retry actions and safe messages.
- AbortSignal cancels in-flight requests on unmount/navigation.
- No automatic infinite retry loops; rate-limit/backoff respected.

### Responsive behavior
- 360px, 768px, 1280px viewports: upload form, document list, and answer view usable without horizontal overflow.
- Touch targets ≥44px; dialogs and menus usable via keyboard.

### Cross-user isolation (E2E with local two-user fixture)
- User B cannot see, get, delete, download, retrieve, or generate an answer citing User A's document.
- All cross-user attempts return/are rendered as 404/empty evidence; User A's row remains intact.

## 4. Explicitly not testable yet

All frontend rows in §3 are **NOT EXECUTED**. They require Task 11B implementation. No frontend test count may be reported until then.

Live Supabase/Gemini provider behavior, real Storage signed URL expiry, and real prompt-injection resistance are also not testable in this environment and are out of scope for Task 11A.

## 5. Acceptance gates for future Task 11B

```sh
cd frontend
npm run typecheck     # tsc --noEmit, strict
npm run lint          # eslint + typescript-eslint + react-hooks
npm run test          # vitest run
npm run build         # vite build
```

Plus backend regression unchanged: `cd backend && uv run pytest -q`, `ruff check .`, `ruff format --check .`, `mypy app`.

One manual local end-to-end smoke test (upload → ready → ask → cited answer) is required before full-stack acceptance; it must use mocked Gemini and disposable local infrastructure.
