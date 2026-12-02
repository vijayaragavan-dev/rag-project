# Frontend Integration Architecture (Task 11A specification)

**Status: planning document only. No React application, dependency, or source file has been created.**

This specification targets the backend contracts verified in `api-contract-audit.md`. It does not redesign backend APIs.

## 1. Recommended folder structure

```text
frontend/
  .env.example                # VITE_API_BASE_URL, VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY
  package.json
  vite.config.ts
  tsconfig.json
  tailwind.config.js
  postcss.config.js
  index.html
  src/
    main.tsx
    App.tsx
    api/
      client.ts               # one fetch wrapper, auth header, request ID, error decoding
      documents.ts            # upload/list/get/delete/retry/download-url
      retrieval.ts            # POST /retrieval
      answers.ts              # POST /answers
    auth/
      supabase.ts             # Auth-only Supabase client
      AuthProvider.tsx        # session context, refresh-on-401, sign-out
      RequireAuth.tsx         # route guard
    features/
      documents/
        DocumentUpload.tsx
        DocumentList.tsx
        DocumentRow.tsx
        DocumentStatusBadge.tsx
        DocumentDetail.tsx
        useDocuments.ts
        useUpload.ts
      chat/
        QuestionComposer.tsx
        AnswerView.tsx
        CitationList.tsx
        CitationChip.tsx
        useAnswer.ts
    components/
      AppShell.tsx
      ErrorBanner.tsx
      EmptyState.tsx
      LoadingState.tsx
      RetryButton.tsx
      ConfirmDialog.tsx
    hooks/
      usePolling.ts
      useRequestId.ts
    lib/
      format.ts               # bytes, dates, status labels
      citations.ts            # render-safe citation parsing
    types/
      api.ts                  # ErrorEnvelope, pagination
      document.ts
      retrieval.ts
      answer.ts
    styles/
      index.css               # Tailwind entry only
```

## 2. Pages and component architecture

- `/sign-in` — public Supabase Auth sign-in; no backend calls.
- `/documents` — authenticated dashboard: upload panel, filterable/paginated list, retry/delete actions, status polling.
- `/ask` — authenticated question interface: optional document filter, retrieval-only debug view (optional), grounded answer view with citations.
- No conversation list/detail page: `/chat` persistence is not implemented. Do not build UI that assumes `conversationId` exists.
- Keep data fetching in hooks (`useDocuments`, `useUpload`, `useAnswer`); components render loading/empty/error/success states only.
- Avoid a component library or state-management library; use React context for auth and URL/local state for filters.

## 3. Authentication and session handling

- Use `createClient(VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY)` with `persistSession: true`, `autoRefreshToken: true`.
- Supabase JS is for **Auth only**: no `.from()`, no `.storage`, no PostgREST, no direct Storage access.
- `api/client.ts` obtains `getSession()` access token and sends exactly one `Authorization: Bearer <token>` header.
- On 401: call `refreshSession()` once, retry the original request once; if still 401, sign out and route to `/sign-in`. Never loop refreshes.
- On 503 `auth_unavailable`, show a temporary-auth-outage state; do not sign the user out.
- Never put the refresh token in backend requests. Do not log tokens.

## 4. API client architecture

- One `request<T>(path, init)` wrapper:
  - base URL from `VITE_API_BASE_URL`, default `/api/v1` appended;
  - `Content-Type: application/json` for JSON bodies, omitted for `FormData`;
  - `Accept: application/json`;
  - include `X-Request-ID` from the previous error/response when available for correlation;
  - parse JSON, throw a typed `ApiError` with `code`, `message`, `details`, `requestId`, `status`, and `retryAfter`;
  - abort support via `AbortSignal` for long calls.
- Do not expose raw `Response` or SDK objects to components.
- No secrets in the client; only public env vars.

## 5. TypeScript types

Define in `src/types/` with `strict: true`, no `any`.

```ts
type DocumentStatus = 'pending' | 'processing' | 'ready' | 'failed' | 'deleting';
interface DocumentDto {
  id: string; filename: string; mimeType: string; sizeBytes: number;
  pageCount: number | null; status: DocumentStatus;
  errorCode: string | null; errorMessage: string | null;
  ingestionAttempts: number; chunkCount: number;
  createdAt: string; updatedAt: string;
}
interface DocumentList { items: DocumentDto[]; total: number; limit: number; offset: number; }
interface ErrorEnvelope {
  error: { code: string; message: string; details: unknown | null; requestId: string; };
}
interface Citation {
  citationId: string; chunkId: string; documentId: string; documentName: string;
  chunkIndex: number; pageStart: number | null; pageEnd: number | null;
  section: string | null; snippet: string; score: number; contentHash: string;
  sourceAvailable: boolean;
}
interface RetrievedChunk extends Omit<Citation, 'snippet' | 'sourceAvailable'> {
  content: string; tokenCount: number;
}
interface RetrievalResponse {
  question: string; chunks: RetrievedChunk[]; context: string; contextTokens: number;
  chunksFound: number; topK: number; minSimilarity: number;
  insufficientEvidence: boolean; answerGenerated: false;
}
interface AnswerResponse {
  answer: string; citations: Citation[]; insufficientEvidence: boolean;
  answerGenerated: boolean; model: string | null; requestId: string;
  usage: { inputTokens: number | null; outputTokens: number | null; totalTokens: number | null; };
  contextTokens: number; attempts: number; latencyMs: number;
}
```

Use `unknown` plus narrowing for `details`; do not cast blindly.

## 6. Document upload workflow

1. File input accepts `.pdf,.docx,.txt` with keyboard-accessible label.
2. Client checks extension, declared MIME, non-empty, and size ≤ 20 MiB before request.
3. `POST /api/v1/documents` with `FormData` field exactly `file`.
4. On 201: show success, read `Location`, insert the returned pending document into the list, start status polling.
5. On 409: show duplicate document and offer navigation to the existing `details.documentId`.
6. On 413/415/422: show the server's safe message; on 503: show retry action.
7. Clear the file input on success; never log file content or signed paths.

## 7. Document listing and status handling

- `GET /api/v1/documents?limit=&offset=&status=`; default 20 items.
- Render a status badge: `pending`/`processing` with a spinner, `ready` with success styling, `failed` with `errorCode`/`errorMessage`, `deleting` only transiently from a 202 delete response (the list excludes it).
- Poll only while at least one visible document is `pending` or `processing`; exponential backoff with a cap, pause when the tab is hidden.
- Show empty state when `total === 0`; show pagination controls using `total`, `limit`, `offset`.
- Never display `storagePath` or `contentHash` as user-facing fields (the API does not return them).

## 8. Document deletion workflow

- Require confirmation before `DELETE /api/v1/documents/{id}`.
- 204: remove row and show success.
- 202: mark row `deleting`, show "cleanup pending", retry once after 5 seconds (honour `Retry-After`).
- 503 `storage_cleanup_pending`: keep the row visible as `deleting`, show retry after 5 s.
- 404: remove row from local state; do not report as an error.

## 9. Question-and-answer interface

- Textarea with 1–2000 character constraint; optional multi-select of up to 20 owned document IDs.
- Primary action `POST /api/v1/answers`. Optional "retrieve only" action uses `POST /api/v1/retrieval` for debugging and does not fabricate an answer.
- On 200 with `insufficientEvidence: true`: render the fixed answer text and no citations; do not present it as an AI answer.
- On 200 with `answerGenerated: true`: render `answer` with sanitized Markdown and `citations`; show model/usage/latency only as secondary metadata.
- On 502/503/504: show safe error with request ID and retry action; never display provider internals.
- No conversation history UI: the backend does not persist conversations.

## 10. Citation rendering and document references

- Render only server-provided citations from the `citations` array.
- In the answer, recognize `[S<n>]` labels and link each to the matching citation entry.
- Display `documentName`, page range (`pageStart`/`pageEnd`) only when non-null, `section` when present, and the server-built `snippet` (≤500 chars).
- `sourceAvailable: false` means the source was deleted/non-ready; do not show a download link.
- Download link, when offered, must first call `/documents/{documentId}/download-url` and only then use the returned short-lived URL. Never construct a Storage URL in the browser.
- Use `react-markdown` + `rehype-sanitize`; no raw HTML, no images, links restricted to `http`/`https`.

## 11. Loading, empty, error, and retry states

- Every data screen implements all four states explicitly.
- Loading: skeleton rows/spinner with accessible status text.
- Empty: explanatory empty state with primary action (upload or ask).
- Error: safe server message, error code, request ID, and retry button where appropriate.
- Retry: single explicit action per failure; no automatic infinite retries.

## 12. API failure and authentication-expiry handling

| Situation | Frontend behavior |
| --- | --- |
| 401 | refresh once, retry once, then sign out |
| 403 `forbidden` | reserved; show generic access error |
| 404 `document_not_found` | treat as missing; remove from list |
| 409 duplicate/retry/limit | show actionable message with details |
| 413/415/422 | show validation error; no retry |
| 429 | if returned, honour `Retry-After` and back off |
| 500/502/503/504 | show safe message + request ID; bounded retry |
| Network error | offline banner; retry when online |

## 13. Frontend environment variables

```text
VITE_API_BASE_URL=http://localhost:8000
VITE_SUPABASE_URL=
VITE_SUPABASE_PUBLISHABLE_KEY=
```

All `VITE_*` values are public at build time. Never place `SUPABASE_SECRET_KEY`, `GEMINI_API_KEY`, `DATABASE_URL`, `DATABASE_WORKER_URL`, or `SUPABASE_JWT_SECRET` in frontend code or env.

## 14. Security requirements

See `security-requirements.md`. Key points: auth-only Supabase client, no direct DB/Storage access, no token or signed-URL logging, sanitized Markdown, strict CSP, no secrets in bundle.

## 15. Responsive UI and accessibility

- Mobile-first Tailwind layout: single column on small screens, two-pane document list/detail on larger screens.
- Semantic HTML: `<main>`, `<nav>`, `<form>`, `<table>`/role-equivalent for lists, labelled inputs.
- Keyboard: every action reachable by Tab/Enter/Space; upload input has a visible label; dialogs trap focus and close with Escape.
- ARIA: `aria-live="polite"` for status/answer updates; `aria-busy` while loading; `aria-invalid` with error text on validation failures.
- Contrast: WCAG AA for text and status badges; do not use color alone for status.
- Respect reduced motion; avoid auto-playing animations.
