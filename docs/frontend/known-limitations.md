# Known Limitations and Unverified Behavior (Task 11B)

## 1. Live integrations not verified

- **Supabase Auth:** no real sign-in/session/token refresh was performed. Browser inspection used a fake localStorage session and placeholder public env vars. The `localStorage` XSS residual risk (AUTH4) remains.
- **Backend:** no live API call was made in browser tests; fetch was mocked. Automated frontend tests also mock all providers.
- **Storage:** no real signed URL was requested or followed. The 60-second URL is treated as a temporary bearer credential in code and documentation only.
- **Gemini:** no real generation call was made. Answer/citation rendering was exercised with deterministic fixtures.

## 2. Authentication behavior

- The 401 path clears the session and signs out. The documented "refresh once, retry once" behavior from `authentication-and-authorization.md` §6 is **not implemented** in this iteration. A token that expires mid-request will require the user to sign in again.
- 403 has no dedicated UI beyond the generic safe error path; the backend has no v1 trigger for `forbidden`.
- The Supabase client uses `persistSession: true`/`autoRefreshToken: true` as documented for v1; an httpOnly-cookie/BFF design (AUTH4) remains a future ADR.

## 3. Product gaps inherited from the backend

- No `/chat` conversation persistence exists. The frontend deliberately has no chat history, message IDs, or `conversationId`.
- No upload-time magic-byte validation in the browser; the server enforces extension/MIME/size and the ingestion pipeline reports deep failures as `status=failed`.
- No server-side rate limiting on `/api/v1/answers` (QA F2 deferral). A user can still drive provider cost up to bounded retries.
- `/ready` includes only the database check; no embedding/Storage/Gemini readiness is reported.

## 4. Frontend implementation gaps

- Document detail shows only fields returned by the backend; no full chunk viewer exists because the API has no endpoint for it.
- No retrieval-only debug page is exposed. `POST /api/v1/retrieval` is typed in the client but not surfaced in the UI.
- Download uses a temporary anchor click; browser/device download behavior was not verified with a real signed URL.
- Upload progress is not shown because the backend offers no measurable progress; only busy/indeterminate feedback is provided.
- Toast notifications auto-dismiss after 5 s; no persistent notification centre.
- Full keyboard-only and screen-reader audits were not performed; accessibility was addressed through semantic HTML, labels, focus states, ARIA live regions, dialog focus trap, and accessible queries in tests.

## 5. Responsive verification scope

Sign-in, documents, and ask pages were inspected at 1280×900 and 375×812 using Playwright MCP snapshots/screenshots, with `scrollWidth === clientWidth` at mobile width. Intermediate widths (320, 768, 1024, 1440) were not individually screenshotted; responsive behavior is implemented through Tailwind breakpoints (`sm`, `lg`) and mobile card/table transformations.

## 6. Dependency decision

`react-router-dom` was installed because Task 11B explicitly required React Router even though it is absent from `AGENTS.md` §3.1. This is a recorded user-instruction conflict, not an arbitrary addition. No other unapproved runtime dependency was added.

## 7. Artifacts

Screenshots are in `docs/frontend/*.png`. They document mocked/local states only. `task8_debug.log` at repository root was intentionally left untouched.
