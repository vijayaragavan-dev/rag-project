# Task 12C.1 — Security and Authentication Report

## 1. Implemented hardening

### Refresh-once-retry (previous limitation closed)

- `frontend/src/services/api/client.ts` now accepts a `refreshToken` provider. On a 401 it refreshes once, retries the original request with the new access token, and never loops (`skipAuthRetry` guard).
- `frontend/src/features/auth/AuthProvider.tsx` implements a single-flight `refreshAccessToken()` using `refreshSession()`. Concurrent 401s share one refresh operation. Failed refresh signs the user out.
- Tests added in `frontend/src/tests/api-client.test.ts`: successful refresh/retry with new token, failure signs out without retry, and existing 401 handler behavior.

Session storage remains Supabase's documented v1 `localStorage` posture (`persistSession=true`, `autoRefreshToken=true`). No HttpOnly cookie/BFF is claimed. AUTH4 remains a future ADR.

## 2. Verified existing controls

- JWT: RS256/ES256 JWKS verification, pinned algorithms, issuer/audience/exp/nbf/role/sub validation, no `alg=none`, no symmetric JWKS keys, bounded cache and rotation. Legacy HS256 remains opt-in and was not enabled locally.
- Request identity propagation uses transaction-local `set_config(..., true)`.
- Two-user isolation re-verified in Task 12B and full regression: user B could not list/get/download/retrieve/cite user A's data.
- CORS allows only configured origins, no credentials, methods GET/POST/DELETE/OPTIONS, and exposes only request ID, Retry-After, Location.
- Security headers and `no-store` on `/api/v1/*` unchanged.
- Upload validation, parameterised SQL, no client Storage policies, sanitized Markdown, error/log redaction unchanged and covered by tests.
- Dependency audit: `npm audit` 0 vulnerabilities; backend deps are the approved set.

## 3. Findings and disposition

| Finding | Severity | Disposition |
| --- | --- | --- |
| Refresh-once-retry was missing | Medium | Fixed and tested in this stage |
| Per-user rate limiting on `/api/v1/answers` deferred | Medium | Accepted as documented residual risk; production decision required before deployment (QA F2) |
| `localStorage` token readable by injected JS | Medium | Accepted v1 residual risk (AUTH4); mitigated by CSP, sanitized Markdown, short TTL, refresh rotation |
| Live Supabase Auth/RLS unverified | Medium | Expected; no credentials/authorization |
| No critical or high-severity defect found | — | — |

## 4. Tests

- Frontend: 21 Vitest tests passed after refresh changes (5 files), including 2 new refresh tests.
- Backend: 396 passed, 1 skipped with isolated DSNs; offline 366 passed, 31 skipped.
- Reviewer tools: no live provider call; Playwright MCP used for browser-level auth flow in Task 12B/12C.4.
