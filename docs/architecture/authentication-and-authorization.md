# Authentication and Authorization — Enterprise AI Knowledge Assistant

**Status: Proposed design — database baseline locally verified, not deployed.**

- **Date:** 2026-11-28
- **Owner:** `backend-specialist`, reviewed by `rag-architect`
- **Authority:** `architecture-decisions.md` D1, D2, D9, D10, D12. If this document conflicts with the register, the register wins.
- **Scope:** Supabase Auth JWT verification, JWKS handling, claim rules, browser session, database claim propagation, worker identity, service-role boundaries, authorization behavior, and the auth test matrix for v1.
- **Evidence:** no token has been verified, no JWKS fetched, no login performed, no RLS policy exercised, and no authorization test run. Everything below is **Proposed**.

## 1. Identity model

- **Identity provider:** Supabase Auth. The browser signs in with the public publishable key; the backend never issues tokens.
- **Application identity:** the JWT `sub` claim, which is a UUID and becomes `user_id`.
- **Authorization model:** owner-only. There is no admin role, no sharing, no team workspace, and no cross-user access path in v1.
- **Transport:** `Authorization: Bearer <access_token>` on every protected `/api/v1` request. No token in a query string, cookie, or custom header.
- **Derivation rule:** `user_id` is read only from a verified token. A `user_id` in a body, query parameter, path, or header is never authoritative; if a schema accepts such a field, it is ignored or rejected.

## 2. Token verification

### 2.1 Modes

| Mode | When used | Algorithms | Key source | Notes |
| --- | --- | --- | --- | --- |
| `jwks` (default) | Supabase asymmetric signing | `RS256`, `ES256` (pinned allowlist) | `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` | `kid` required; key type must match the algorithm. |
| `hs256` (legacy opt-in) | Only when the project explicitly uses shared-secret signing | `HS256` only | `SUPABASE_JWT_SECRET` (`SecretStr`) | Startup warning; production requires `ALLOW_LEGACY_HS256=true`. |

Reject in every mode: `alg=none`, a missing or unknown `alg`, an algorithm/key-type mismatch, `anon` or `service_role` tokens, tokens longer than 8192 characters, multiple `Authorization` headers, and non-`Bearer` schemes. A JWKS document that contains a symmetric key or an unexpected key type is rejected.

The verifier is an adapter (`JwtVerifier`) behind a narrow interface so the library can be replaced. PyJWT with the `crypto` extra is the proposed implementation; adding it requires project-manager approval under `AGENTS.md` §14.

### 2.2 Claims

| Claim | Rule | Failure |
| --- | --- | --- |
| `iss` | Exact `{SUPABASE_URL}/auth/v1` (configurable override only for a deliberate environment). | `401 invalid_token` |
| `aud` | String or array contains `authenticated`. | `401 invalid_token` |
| `role` | Exactly `authenticated`. | `401 invalid_token` |
| `sub` | Parses as a UUID; becomes `user_id`. | `401 invalid_token` |
| `exp` | Required; `now < exp + leeway`. | `401 token_expired` |
| `nbf` | Optional; `now >= nbf - leeway`. | `401 token_expired` |
| `iat` | Optional; not validated in v1. | — |
| `session_id`, `aal`, `jti` | Optional; retained only in `AuthContext`, never logged. | — |

Leeway is `SUPABASE_JWT_LEEWAY_SECONDS=60` by default, allowed range 0–300. Clock skew beyond the leeway is a 401, not a silent acceptance.

### 2.3 `AuthContext`

```text
AuthContext {
  user_id: UUID,
  role: "authenticated",
  exp: datetime,
  jti: str | None
}
```

The dependency returns this frozen value object or raises a domain `Unauthenticated`/`TokenExpired` error. It never exposes the raw JWT, email, or full claim set. Routes receive `AuthContext`; repositories receive `user_id` explicitly.

### 2.4 JWKS caching and rotation

1. Prefetch at startup with a 5-second timeout. Failure logs a warning; the application still starts.
2. Cache `kid → key` with a `fetched_at` timestamp; TTL 3600 seconds.
3. Unknown `kid` triggers a refresh if at least 30 seconds have passed since the last refresh; otherwise `401 invalid_token`.
4. Refresh failure with a warm cache serves the cached keys (stale-while-error). Refresh failure with no cache returns `503 auth_unavailable`, not 401.
5. Refreshes are single-flight behind an `asyncio.Lock`; redirects are not followed; the URL is derived only from validated settings, so a token cannot steer the fetch (no SSRF).
6. Old keys remain until TTL eviction, which covers normal rotation.

### 2.5 Verification order

1. Parse the `Authorization` header; exactly one header, `Bearer` scheme, non-empty token.
2. Decode the header without trusting it; reject `alg=none`, unknown algorithms, and a missing `kid` in JWKS mode.
3. Resolve the key by `kid`; refresh once if unknown.
4. Verify the signature with the pinned algorithm.
5. Verify `iss`, `aud`, `role`, `sub`, `exp`, and `nbf`.
6. Build `AuthContext`; discard the raw token.

Any token validation failure returns a generic 401 with `WWW-Authenticate: Bearer`; a JWKS fetch failure with no cached keys is the separate `503 auth_unavailable` path. The response does not say whether the signature, issuer, audience, or expiry failed.

## 3. HTTP authorization semantics

| Situation | Status | Code | Notes |
| --- | --- | --- | --- |
| Missing, malformed, or duplicate `Authorization` | 401 | `unauthorized` | `WWW-Authenticate: Bearer`. |
| Bad signature, wrong algorithm, wrong `iss`/`aud`/`role`, non-UUID `sub` | 401 | `invalid_token` | Same message; no detail leak. |
| Expired or not-yet-valid beyond leeway | 401 | `token_expired` | |
| JWKS unavailable with no cached keys | 503 | `auth_unavailable` | Retryable. |
| Resource absent **or** owned by another user | 404 | `document_not_found` / `conversation_not_found` | Identical query shape and message. |
| Valid token, action not permitted by policy | 403 | `forbidden` | Reserved; no v1 ownership path uses it. |
| Valid token, request invalid | 422 | `validation_error` | |

**Why 404 for cross-user access.** A 403 confirms that the resource exists and belongs to someone else. A 404 for both absent and unowned resources avoids that disclosure. The backend queries by `(id, user_id)` and never by `id` alone for user-facing reads.

**No admin bypass.** There is no role that can read another user's documents or conversations through the API. Operational repair uses a controlled migration or a separately approved runbook, not an API endpoint.

## 4. Database claim propagation

### 4.1 Request transactions

Every request-scoped database use runs inside one transaction:

```sql
begin;
select set_config(
  'request.jwt.claims',
  json_build_object(
    'sub', $1::text,
    'role', 'authenticated',
    'aud', 'authenticated',
    'iss', $2::text,
    'exp', $3::bigint
  )::text,
  true
);
-- parameterized repository queries
commit;
```

- The third argument `true` makes the setting transaction-local. A session-level `SET` would leak the identity to the next request on a pooled connection and is forbidden.
- `app_user` is `NOBYPASSRLS`; the owner policies compare `auth.uid()` to `user_id`. Two policies narrow further: a document row is deletable only while `status='deleting'`, and a document update cannot write `processing` — only the worker claim produces that state. RLS is the last line of defense, not the only one.
- Retrieval does not call `auth.uid()`. The app roles have no `USAGE` on schema `auth`, so `match_document_chunks` uses `public.app_current_user_id()` (`SECURITY INVOKER`). RLS policy expressions still resolve `auth.uid()` by OID and were verified to work without schema `USAGE`. See ADR 0002.
- C7 confirmed the deployed `auth.uid()` reads the legacy `request.jwt.claim.sub` first and `request.jwt.claims->>'sub'` second. The backend sets the JSON key; the accessor honours both. DB2 is resolved.
- Claims are set even when the repository also filters by `user_id`. Defense in depth is deliberate.
- If a transaction cannot set claims (for example, the connection is unhealthy), it must abort with `503 database_unavailable`, not run unscoped.

### 4.2 Worker claim and impersonation

The ingestion worker uses `app_worker` and does **not** use a `SECURITY DEFINER` function. The flow is:

1. **Claim without owner claims.** The narrow `documents_worker_jobs_select` policy exposes `pending`, `processing`, and `deleting` rows across users for reconciliation reads. `documents_worker_jobs_claim` updates only `pending` → `processing`; `documents_worker_jobs_fail` updates only `processing` → `failed`. A single `UPDATE ... FROM (SELECT ... FOR UPDATE SKIP LOCKED)` claims one row and increments `ingestion_attempts`.
2. **Set owner claims.** In the same transaction, set `request.jwt.claims` to the claimed `user_id`. `auth.uid()` now equals the document owner.
3. **Work under owner policies.** Chunk select/insert/delete and document finalization use the owner-scoped policies. The fencing predicate (`id`, `user_id`, `status='processing'`, `ingestion_attempts=claimed_attempt`) is the correctness gate.
4. **Reconciliation.** Rows already in `deleting` are visible through the jobs policy. The worker deletes the storage object with the service role, then deletes the row through `documents_worker_deleting_delete`. It never reads `messages`; citation snippets were redacted by the request transaction that set `deleting`.

**Residual risk.** `app_worker` can call `set_config` with any `sub`. RLS protects against application bugs and accidental cross-tenant queries, not a compromised worker credential. Credential custody, separate credentials, least privilege, and connection restriction are the real boundary. A future `job_leases` table with lease-scoped policies would narrow this; it is not in v1.

## 5. Service-role boundaries

| Allowed | Forbidden |
| --- | --- |
| Migrations and schema/RLS changes. | Any user-scoped `documents`, `document_chunks`, `conversations`, or `messages` query. |
| Storage bucket administration. | Frontend bundle, `VITE_*`, logs, or error details. |
| Signed-URL creation **after** an ownership and status check. | Bypassing RLS because "the API already checked". |
| One-off operational repair with explicit approval and a recorded runbook. | Using the service role as a shortcut for a missing policy. |

The service role bypasses RLS and storage policies. A service-role query that forgets `user_id` is a cross-tenant breach; code review and tests must treat it as a security defect, not a style issue.

## 6. Browser session

- **Supabase JS is used for Auth only.** The frontend calls `signInWithPassword`, `refreshSession`, `signOut`, and `getSession`; it never calls `.from()`, `.storage`, or any PostgREST/Storage method.
- **Session storage:** Supabase's default browser storage (`localStorage`) in v1, with `persistSession=true` and `autoRefreshToken=true`. The access token is short-lived (proposed 3600 seconds); the refresh token is rotated by Supabase.
- **API calls:** the frontend attaches `Authorization: Bearer <access_token>` to every backend request. It does not send the refresh token to the backend.
- **401 handling:** call `refreshSession()` once and retry the request once. If the retry still returns 401, sign out, clear the session, and route to sign-in. Do not loop refreshes.
- **No direct data access:** the frontend has no application table grants, no storage policy of any kind (ADR 0003), and no database credentials. Supabase JS is not used as a data client.
- **XSS residual risk:** a token in `localStorage` is readable by injected JavaScript. Mitigations are a strict CSP with no inline scripts, sanitized Markdown (no raw HTML, no images, `http`/`https` links only), short token TTL, and refresh rotation. An httpOnly-cookie/BFF design is a future ADR; it is not v1.
- **No secrets in the bundle:** only `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, and `VITE_API_BASE_URL` are public. The Supabase secret key, Gemini key, database URL, and JWT secret are server-only.

## 7. Signed URL flow

1. The client calls `GET /api/v1/documents/{id}/download-url` with a Bearer token.
2. The backend verifies the token, loads the document by `(id, user_id)`, and returns 404 for absent or cross-user.
3. A document that is not `ready` returns `409 document_not_ready`. A `deleting` document returns 404.
4. The backend derives `storage_path` from the database row only; it never accepts a client path.
5. The backend creates a 60-second signed URL with `Content-Disposition: attachment` using the service-role storage client.
6. The response is `Cache-Control: no-store`; the URL is never logged, embedded in an error, or sent to analytics. The frontend opens it with `noopener,noreferrer` and does not cache it.
7. URL generation failure returns `503 storage_unavailable`.

A signed URL is a bearer capability for its TTL. Anyone who obtains it can download the object until it expires; this is accepted for 60 seconds and mitigated by TLS, no-store, and no logging. No storage policy grants direct client read access, so this endpoint is the only download path (ADR 0003).

## 8. Authorization matrix

| Action | Anonymous | Owner | Authenticated non-owner | `app_user` | `app_worker` | Service role |
| --- | --- | --- | --- | --- | --- | --- |
| `GET /health`, `GET /ready` | 200 | 200 | 200 | n/a | n/a | n/a |
| Upload document | 401 | 201 | 201 (own) | DML under claims | No | Forbidden for user data |
| List/get own documents | 401 | 200 | 200 (own only) | SELECT under claims | Claimed/in-flight rows only | Forbidden |
| Get/delete/retry another user's document | 401 | — | 404 | 0 rows | — | Forbidden |
| Download URL for own ready document | 401 | 200 | 200 (own only) | SELECT under claims | — | Storage admin after ownership check |
| Chat over own ready documents | 401 | 200 | 200 (own only) | SELECT under claims | — | Forbidden |
| Read/delete another user's conversation | 401 | — | 404 | 0 rows | — | Forbidden |
| Cross-user retrieval with crafted `documentIds` | 401 | — | 404 from the ownership pre-check | RLS + explicit `user_id`; SQL filter would return empty | — | Forbidden |
| Insert a chunk/message referencing another user's parent | 401 | — | Rejected | Composite FK + RLS | Composite FK + RLS | Forbidden |

Rules: `user_id` comes only from verified `sub`; every repository method takes `user_id`; cross-user is always 404; no admin role exists in v1.

## 9. Configuration

| Name | Type | Default | Validation |
| --- | --- | --- | --- |
| `SUPABASE_URL` | `HttpUrl` | required | HTTPS in production. |
| `SUPABASE_SECRET_KEY` | `SecretStr` | required | Storage administration only; never reaches the browser. |
| `SUPABASE_JWT_VERIFICATION_MODE` | enum | `jwks` | `jwks` or `hs256`. |
| `SUPABASE_JWT_ALGORITHMS` | list[str] | `RS256,ES256` | Pinned allowlist; `none` forbidden. |
| `SUPABASE_JWT_AUDIENCE` | str | `authenticated` | Non-empty. |
| `SUPABASE_JWT_ISSUER` | str | `{SUPABASE_URL}/auth/v1` | Exact match. |
| `SUPABASE_JWT_LEEWAY_SECONDS` | int | `60` | 0–300. |
| `SUPABASE_JWT_SECRET` | `SecretStr?` | none | Required iff `hs256`; ≥32 chars. |
| `ALLOW_LEGACY_HS256` | bool | `false` | Must be true for HS256 in production. |
| `SUPABASE_JWKS_CACHE_TTL_SECONDS` | int | `3600` | 60–86400. |
| `SUPABASE_JWKS_MIN_REFRESH_INTERVAL_SECONDS` | int | `30` | 5–300. |
| `SUPABASE_JWKS_TIMEOUT_SECONDS` | int | `5` | 1–30. |
| `SIGNED_URL_TTL_SECONDS` | int | `60` | 30–300. |

`SUPABASE_PUBLISHABLE_KEY` (`sb_publishable_...`) is frontend-only, exposed as `VITE_SUPABASE_PUBLISHABLE_KEY`, and is not part of backend settings. `SUPABASE_SECRET_KEY` (`sb_secret_...`) is the service-role-equivalent server key; a legacy `service_role` JWT is accepted only until the legacy keys are retired.

Startup validation aggregates errors and logs field names only, never values or DSNs. `SUPABASE_JWT_SECRET` is never printed, even when it is the cause of a configuration failure.

## 10. Auth test matrix

**Not run. Required before auth is accepted.**

| ID | Case | Expected |
| --- | --- | --- |
| A1 | No `Authorization` header | 401 `unauthorized` |
| A2 | Malformed scheme, two headers, token in query | 401 |
| A3 | Expired token | 401 `token_expired` |
| A4 | `nbf` beyond leeway | 401 `token_expired` |
| A5 | Bad signature, `alg=none`, HS256 in JWKS mode | 401 `invalid_token` |
| A6 | Wrong `iss`, wrong `aud`, `role=anon`, `role=service_role`, non-UUID `sub` | 401 `invalid_token` |
| A7 | Expired within 60-second leeway | 200 |
| A8 | Unknown `kid` triggers exactly one refresh | 200, or 401 if refresh fails |
| A9 | JWKS outage with a warm cache | Request succeeds |
| A10 | JWKS outage with no cache | 503 `auth_unavailable` |
| A11 | User B GET/DELETE/retry/chat on A's document | 404, A's row intact |
| A12 | User B read/delete A's conversation | 404, intact |
| A13 | `user_id` supplied in body or query | Ignored or 422; never authoritative |
| A14 | `app_user` claims A selects B's rows | 0 rows |
| A15 | `app_user` claims A inserts `user_id=B` | `42501` |
| A16 | `app_worker` without claims sees only in-flight documents | No chunks, conversations, or messages |
| A17 | `app_worker` claims A sees only A's chunks | B's chunks invisible |
| A18 | Worker finalizes with the wrong attempt | 0 rows, rollback |
| A19 | Service role selects all rows | Bypass demonstrated; repository filter tested separately |
| A20 | Logs after auth failures and successes | No JWT, claim dump, email, or secret |

Frontend tests: token attached to API calls; one refresh-and-retry on 401; sign-out on second 401; no Supabase data calls; no secret in the bundle; CSP blocks inline script in a browser smoke test.

## 11. Open issues

| # | Issue | Owner | Needed before |
| --- | --- | --- | --- |
| O2 | Actual Supabase JWKS vs legacy HS256 configuration. **Narrowed:** current key is ES256 (ECC P-256); a previous HS256 key remains for unexpired legacy tokens. | PM / backend | Auth implementation. |
| AUTH1 | JWT library selection and dependency approval. | PM | Backend scaffold. |
| AUTH2 | Exact access-token TTL and refresh settings. | PM / frontend | Auth implementation. |
| AUTH3 | `auth.uid()` claims-key variant in the deployed project. **Resolved:** C7 measured legacy key first, JSON key second; the accessor honours both. | DB | RLS verification. |
| AUTH4 | Whether a future httpOnly-cookie/BFF session replaces `localStorage`. | Architect | Post-v1 security review. |
| AUTH5 | Account-deletion storage sweep and session revocation behavior. | Backend / DB | Production. |
| AUTH6 | Audit logging of authentication events. | Security | Production. |

No token has been verified, no JWKS fetched, and no live authorization test run. The migration set has been exercised locally against the RLS and authorization matrix; the project has not. This document is a contract, not evidence.
