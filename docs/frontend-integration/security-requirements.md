# Frontend Security and Integration Boundaries (Task 11A)

**Status: requirements specification. No frontend code exists yet.**

These requirements follow `AGENTS.md` §8, ADR 0003, and the verified backend contracts in `api-contract-audit.md`.

## 1. Secrets and public configuration

- The only frontend environment variables are `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_PUBLISHABLE_KEY`.
- Never expose `SUPABASE_SECRET_KEY` (`sb_secret_...` or legacy `service_role`), `GEMINI_API_KEY`, `DATABASE_URL`, `DATABASE_WORKER_URL`, or `SUPABASE_JWT_SECRET` in source, env, logs, errors, bundle, or screenshots.
- Any `VITE_*` value is public at build time. Treat the publishable key as public but not as an authorization credential.
- Do not create or commit `.env` files; provide `.env.example` only.

## 2. Authentication and authorization boundaries

- Supabase JS is used for Auth only (`signInWithPassword`, `getSession`, `refreshSession`, `signOut`). No `.from()`, no PostgREST, no `.storage`.
- Backend derives `user_id` exclusively from the verified JWT. The browser must never send `userId`, `user_id`, owner, or ownership fields. A body/query field is not an identity source.
- Every `/api/v1/*` request carries exactly one `Authorization: Bearer <access_token>` header. No token in query strings, cookies controlled by frontend JS, or custom headers.
- On 401: refresh once and retry once; on second 401, sign out and navigate to sign-in. Do not loop.
- Cross-user access returns 404; the frontend must not surface "exists but forbidden" distinctions.

## 3. Database and Storage boundaries

- The browser never connects directly to PostgreSQL/PostgREST. No Supabase data client.
- ADR 0003: the `documents` bucket is private with zero client Storage policies. The frontend must not upload to or read from Storage directly.
- Uploads go only through authenticated `POST /api/v1/documents`.
- Downloads go only through `GET /api/v1/documents/{id}/download-url`; the backend verifies ownership/status and returns a short-lived signed URL.

## 4. Signed download URLs

- Treat the returned URL as a temporary bearer credential with a 60-second lifetime (`SIGNED_URL_TTL_SECONDS`).
- Do not log, persist, cache, screenshot, or send the URL to third parties. Do not place it in analytics events or error reports.
- Use it immediately (e.g., temporary link click or `window.open`). Do not build a Storage path client-side.
- Do not claim immediate revocation: expiry behavior is provider-controlled and live behavior is NOT VERIFIED.

## 5. Logging and data handling

- Never log access tokens, refresh tokens, signed URLs, API keys, full prompts, or document contents.
- Log only safe metadata: status codes, error codes from the envelope, request IDs, document IDs (not paths), and durations.
- Error banners show only server-provided safe `message` and `requestId`; never raw exception text.
- Avoid storing document text in browser storage, analytics, or service workers.

## 6. Rendering security

- Render model answers with `react-markdown` + `rehype-sanitize`.
- No raw HTML via `dangerouslySetInnerHTML`; no images from document content; links restricted to `http`/`https` with `rel="noopener noreferrer"` and `target="_blank"`.
- Render citations only from validated server `citations` entries. Never fabricate page numbers, filenames, or citation IDs. Treat `[S<n>]` text in the answer as a label to match against the array, not as trusted data.
- CSP: strict, no inline scripts, consistent with the backend's API CSP. This mitigates the documented `localStorage` token XSS residual risk.

## 7. Token storage posture

- v1 uses Supabase's default browser storage (`localStorage`) with `persistSession=true` and `autoRefreshToken=true`, as documented in `authentication-and-authorization.md` §6.
- Residual risk: injected JavaScript can read the token. Mitigations: strict CSP, sanitized rendering, short token TTL, refresh rotation, and no third-party scripts.
- An httpOnly-cookie/BFF design is a future ADR (AUTH4), not part of this task.

## 8. Request and file constraints

- 20 MiB max file size; allowed extensions `pdf`, `docx`, `txt`; canonical MIME must match; filename sanitized server-side.
- Question 1–2000 characters; document filter max 20 IDs; list pagination `limit` 1–100, `offset` 0–10,000.
- Client-side checks are UX only; the backend remains authoritative.

## 9. Unresolved security limitations (carry forward)

1. No frontend exists yet, so none of these controls has been implemented or tested.
2. Live Supabase Auth, Storage, and RLS are NOT VERIFIED; all backend evidence is local/disposable or mocked.
3. Signed URL expiry/revocation behavior is NOT VERIFIED against real Supabase Storage.
4. Real Gemini grounding and prompt-injection resistance are NOT VERIFIED; only mocked provider tests exist.
5. Per-user rate limiting on `/api/v1/answers` is explicitly deferred (QA F2). A paid-provider endpoint without a throttle must be considered before production.
6. No conversation persistence exists; do not build UI implying durable chat history.
7. `localStorage` token exposure remains a documented residual risk pending AUTH4.
