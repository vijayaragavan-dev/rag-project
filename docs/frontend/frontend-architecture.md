# Frontend Architecture (as implemented)

## 1. Structural overview

```text
frontend/
  public/
  src/
    app/App.tsx                  # routes, providers, lazy pages
    components/
      ui/Button.tsx              # Button, IconButton
      ui/FormControls.tsx        # Input, Textarea, Select
      ui/Dialog.tsx              # Dialog, Toast, PageHeader
      layout/AppShell.tsx        # desktop rail + mobile top bar/drawer
      feedback/States.tsx        # StatusBadge, Skeleton, EmptyState, ErrorState
    features/
      auth/AuthProvider.tsx      # session context + API client configuration
      auth/supabase.ts           # Auth-only Supabase client
      auth/SignInPage.tsx
      auth/RequireAuth.tsx
      documents/DocumentsPage.tsx
      documents/UploadPanel.tsx
      documents/useDocuments.ts
      answers/AskPage.tsx
      answers/AnswerView.tsx
      answers/Citations.tsx
    services/api/client.ts       # one fetch wrapper, typed errors
    services/api/documents.ts
    services/api/answers.ts
    hooks/                       # reserved; current logic lives in feature hooks
    types/api.ts
    utils/format.ts
    styles/tokens.css
    styles/index.css
    tests/
  index.html, package.json, tsconfig.json, vite.config.ts,
  vitest.config.ts, tailwind.config.js, postcss.config.js,
  eslint.config.js, .prettierignore, .env.example
```

## 2. Routing and state

- `BrowserRouter` in `main.tsx`; routes in `App.tsx`.
- `/sign-in` is public; `/documents` and `/ask` are wrapped in `RequireAuth` and `AppShell`.
- Unknown paths and `/` redirect to `/documents`.
- Pages are lazy-loaded through `React.lazy` + `Suspense`; four small chunks were produced by the production build.
- Server state lives in feature hooks (`useDocuments`, AskPage local state). Form state is local. No global state manager.

## 3. Authentication boundary

- `getSupabaseClient()` constructs a client only when both public env vars are present.
- Auth options: `persistSession: true`, `autoRefreshToken: true`, `detectSessionInUrl: true` (v1 documented posture).
- `AuthProvider` subscribes to `onAuthStateChange`, restores `getSession()` on mount, and exposes `signIn`/`signOut`.
- `configureApi()` centralizes token retrieval and the 401 handler in `services/api/client.ts`. On 401 the provider clears the session and signs out; `RequireAuth` redirects to sign-in. No refresh-once retry loop was implemented in this iteration (documented limitation).
- Supabase JS is never used for `.from()` or `.storage`.

## 4. API client

- One `apiFetch<T>(path, options)` in `services/api/client.ts`.
- `BASE_URL` from `VITE_API_BASE_URL`; `API_PREFIX = '/api/v1'`.
- Attaches `Authorization: Bearer ...`, sets JSON `Content-Type` only for non-FormData bodies, uses `AbortController` with a default 30 s timeout and caller signal forwarding.
- Maps the backend envelope `{error:{code,message,details,request_id}}` to `ApiError`. Both `requestId` and snake_case `request_id` are accepted. Network failures map to `network_error`; `Retry-After` is parsed.
- Services `documents.ts` and `answers.ts` are thin, typed wrappers; no component calls `fetch` directly.

## 5. Feature behavior

### Documents
- `useDocuments` polls every 4 s only while a visible item is non-terminal, capped at 30 polls, and pauses on hidden tabs.
- Upload validates extension, non-empty file, and 20 MiB locally; server remains authoritative.
- Delete uses a focus-managed dialog; 204/202/404/503 are handled distinctly.
- Download requests a signed URL from the backend and uses a temporary anchor; the URL is never logged or stored.

### Answers
- Question validation: 1–2000 chars, optional ready-document filter capped at 20.
- `answersApi.answer()` calls `POST /api/v1/answers`; `answersApi.retrieve()` exists for `POST /api/v1/retrieval` but no primary page exposes it.
- `AnswerView` renders sanitized Markdown (`rehypeSanitize`, no `rehypeRaw`), converts verified `[S<n>]` labels into links to citation anchors, and refuses to link unknown labels.
- `CitationList` shows server-provided document names, page/section, snippet, and score; no fabricated metadata.

## 6. Dependency decisions

- `react-router-dom` was added because Task 11B explicitly required React Router, overriding its absence from the approved table in `AGENTS.md` §3.1. Recorded as an authorized conflict.
- No UI component library, state manager, form library, or extra HTTP client was added.
- `vitest` was upgraded to 5.1.2 to eliminate three audit vulnerabilities (1 moderate, 2 critical); this required splitting test config into `vitest.config.ts`.

## 7. Performance posture

- Route-level code splitting; four lazy chunks plus small shared chunks.
- Production CSS 15.16 kB (4.19 kB gzip), main JS 272.80 kB (87.09 kB gzip), answer chunk 132.33 kB (41.25 kB gzip) from react-markdown/sanitizer.
- No images beyond an inline SVG favicon; no gradients, blur, or continuous animations; reduced-motion CSS; bounded polling; request cancellation.

## 8. Contract alignment

The frontend targets actual backend routes/fields. Known contract differences are documented in `docs/frontend-integration/api-contract-audit.md` §8 and `known-limitations.md`; no backend behavior was changed to simplify the UI.
