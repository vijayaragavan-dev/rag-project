# ADR 0003 — Private Storage bucket with backend-controlled document access

- **Status:** Accepted
- **Date:** 2026-12-01
- **Deciders:** User (explicit approval of Option A on 2026-12-01); recorded by the project manager
- **Supersedes:** None. This record supersedes the C5 preflight result for `CREATE POLICY` on `storage.objects` (§4), not another ADR.
- **Related:** R3 Stage 1 in `docs/test-evidence/r3-storage-inspection/`; `supabase/migrations/20261128120700_storage.sql`; `docs/security-audit-remediation.md` (R3, R5); `docs/milestone-1-database-foundation-plan.md` (C5); `docs/architecture/database-design.md` §8.3, §10, §11; `docs/architecture/authentication-and-authorization.md` §5–§7; `docs/architecture/api-contracts.md` §4.4, §4.6, §8, §10; `docs/architecture/security-design.md` §4, §6, §10, §15

## 1. Context and problem

The v1 design stores original documents in a private Supabase Storage bucket named `documents`. The browser is not a Storage client: uploads and downloads go through the FastAPI backend. Downloads are issued as short-lived signed URLs.

Migration 8 (`20261128120700_storage.sql`) was authored with two statements in one file:

1. `insert into storage.buckets (id, name, public) values ('documents', 'documents', false) on conflict (id) do nothing;`
2. `create policy documents_storage_owner_select on storage.objects for select to authenticated using (bucket_id = 'documents' and (storage.foldername(name))[1] = auth.uid()::text);`

The policy is not used by any v1 flow. It was written as a defense-in-depth guard for a hypothetical future direct-read path. R3 Stage 1 measured the live role graph before anything was applied and found that the migration role cannot execute statement 2. Each migration file is applied in a single transaction, so statement 1 rolls back with it.

The gap this record closes: migration 8 cannot be applied as authored, and a decision is required on whether to obtain table ownership for the policy (B), escalate the migration role (C), skip the migration (D), or drop the policy and rely on backend authorization (A). The user approved Option A on 2026-12-01.

Out of scope: Storage API behavior and cross-user isolation (R3 Stage 2), account-deletion storage cleanup (O11/AUTH5), malware scanning, the parser sandbox, and the design of any future direct-read path.

**Approved decision, recorded in substance:**

> **Approved 2026-12-01.** The `documents` bucket stays private. The incompatible direct-client `SELECT` policy is removed from migration 8. All document access is authorized by the FastAPI backend and delivered through short-lived signed URLs where appropriate. This approval authorizes documentation and planning only.

This record captures the decision only. No migration, role, grant, bucket, or policy has been changed; the removal is proposed in §6 and listed as not executed in §13.

## 2. Evidence — measured Storage ownership and grants

All values in this section are **measured** by R3 Stage 1 (read-only, 2026-12-01) unless explicitly marked otherwise. Sources are `inspection-report.md` §4 and `README.md` in `docs/test-evidence/r3-storage-inspection/`.

| Fact | Measured value |
| --- | --- |
| Server | PostgreSQL 17.12 (`server_version_num=170012`) |
| Owner of `storage.objects` and `storage.buckets` | `supabase_storage_admin` |
| Owner of schema `storage` | `supabase_admin`; all 10 relations in the schema are owned by `supabase_storage_admin` |
| `postgres` is the owner | `is_owner=false` on both tables |
| `postgres` membership in the owner | `member_storage_admin=false`, `usage_storage_admin=false`, `set_storage_admin=false` |
| `postgres` superuser | `rolsuper=false`; `BYPASSRLS=true`; `CREATEROLE=true` |
| `supabase_storage_admin` | `rolsuper=false`, `BYPASSRLS=false` |
| Live buckets | 0 |
| Live objects | 0 |
| Live policies in schema `storage` | 0 (`pg_policies` and `pg_policy` both report 0) |
| `documents` bucket | absent |
| `documents_storage_owner_select` policy | absent |
| Table-level ACL | `authenticated` and `anon` hold `arwd` on `storage.objects` and `storage.buckets`; `service_role` has the full set; `postgres` has the full set with grant option |
| Column-level ACL | `authenticated` holds `SELECT`/`INSERT`/`UPDATE` on all 15 `objects` columns and all 14 `buckets` columns (406 column-privilege rows) |
| RLS | enabled on both tables, forced on neither, with zero policies |
| Rows visible to a non-`BYPASSRLS` role | zero, regardless of the table and column grants |

The broad `authenticated`/`anon` grants are the platform default. They are **not** an ownership grant and not a substitute for a policy. `postgres` and `service_role` bypass RLS, so their reads do not model what `authenticated` sees.

Supporting function facts, also measured:

| Object | Measured definition or behavior |
| --- | --- |
| `auth.uid()` | `select coalesce(nullif(current_setting('request.jwt.claim.sub', true), ''), (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'))::uuid`; owner `supabase_auth_admin`; `SECURITY DEFINER` false; `STABLE`; `EXECUTE` granted to `PUBLIC` |
| `storage.foldername('file.pdf')` | `[]` |
| `storage.foldername('user//file.pdf')` | `["user", ""]` |
| `storage.foldername('user/doc/file.pdf/')` | `["user", "doc", "file.pdf"]` |
| `storage.foldername('user/doc')` | `["user"]` |
| Normal three-segment path | first two segments |

`storage.foldername` splits on `/` and drops the last segment. A leading slash or a doubled slash can place an empty string in the first position.

**Evidence-integrity caveat.** The R3 package contains 48 probe entries: 46 without error and 2 with `error=True`, both in the `extra3` pass. The error text for those two was not captured. No conclusion in this record depends on them, but the package must not be described as "0 query errors".

## 3. Why `postgres` cannot create the policy

On this server, `CREATE POLICY` requires the creating role to own the table; superusers also pass the ownership check. `postgres` fails every branch of that test:

- it does not own `storage.objects` (`is_owner=false`);
- it is not a member of `supabase_storage_admin` (`member/usage/set` all false);
- it cannot `SET ROLE` to the owner;
- it is not a superuser (`rolsuper=false`).

The expected result, **predicted and not executed**:

```text
ERROR:  must be owner of table objects
SQLSTATE: 42501
```

| Statement | Status |
| --- | --- |
| `insert into storage.buckets (...)` by `postgres` | Permitted by table privilege; measured as succeeding inside a rolled-back transaction (probe F in `docs/progress.md`). |
| `create policy ... on storage.objects` by `postgres` | Not executable. `42501` is predicted from the measured role graph, **not observed**. |
| Applying migration 8 as authored | Fails atomically. The preceding bucket insert rolls back. |

The per-file transaction is the second half of the defect: `psql --single-transaction` was used by the R2 harness, and the Supabase CLI applies each migration in its own transaction. The CLI's transaction behavior was **not measured**; it is stated here as expected behavior, not as evidence. Nothing has been applied to Supabase, so no bucket and no policy exist.

## 4. C5 reclassification

The original C5 probe recorded that `create policy` on `storage.objects` succeeded inside a rolled-back transaction. It did **not** record the execution role.

Three explanations are compatible with the evidence and cannot be distinguished:

1. The probe ran as a different role, such as `supabase_admin` or the table owner.
2. The probe ran against a local stub where the migration role owned `storage.objects`.
3. The original result was misrecorded.

The stub blind spot is concrete. `docs/test-evidence/m1-migration-apply/sql/00_stubs.sql` creates `storage.objects` locally, and the local migration role owns it. That is why the local R2 apply and rerun matrix show migration 8 succeeding and the policy already present on rerun. Local success does not model live ownership.

**C5's old "verified" status is superseded.** Policy creation on `storage.objects` is unverified and blocked. This record does not claim C5 was verified, and does not claim the `42501` was executed.

## 5. Alternatives considered

| Option | What it means | Trade-offs | Verdict |
| --- | --- | --- | --- |
| **A — private bucket, backend-controlled access** | Keep the bucket insert. Remove the `SELECT` policy from migration 8. All access is authorized by FastAPI; the service role is used only after an ownership and status check; downloads are 60-second signed URLs. | Stricter than a per-user policy: zero policies deny all direct client rows. Cost: a future direct-read path needs a new deliberate migration, policy, and ADR. | **Approved** |
| **B — create the policy as the authorized Storage owner role** | Create `documents_storage_owner_select` as `supabase_storage_admin` or `supabase_admin`, outside migration 8 (dashboard SQL or a controlled runbook). | Preserves the policy, but breaks "all schema in migrations" reproducibility and needs owner credentials or console access. The migration file cannot stay as authored regardless. | Rejected |
| **C — grant `supabase_storage_admin` to `postgres`** | `grant supabase_storage_admin to postgres` with `SET` or `ADMIN`. | Persistent privilege escalation for the migration role, broad and security-sensitive, and not justified for one unused policy. | Rejected |
| **D — apply migrations 1–7 only and defer 8** | Leave the bucket and policy unapplied. | The migration set is incomplete and the bucket is missing, so upload cannot work. Defers the decision without reducing work. | Rejected |

Option A is the least-privilege choice for a design in which the frontend never accesses Storage. It also avoids a grant that would outlive the policy it was created for.

## 6. Decision

1. The `documents` bucket stays private (`public=false`). The bucket insert remains in migration 8.
2. The `documents_storage_owner_select` policy creation is removed from migration 8. This is a **proposal** in this record; no file has been edited (§11, §13).
3. No storage `SELECT`, `INSERT`, `UPDATE`, or `DELETE` policy exists for `authenticated` or `anon`, in migration 8 or elsewhere. Zero policies is the intended state, not an omission.
4. No role membership, grant, or ownership change is made to `postgres`, `supabase_storage_admin`, or `supabase_admin`.
5. All document access is authorized by the FastAPI backend. The frontend never holds a Storage credential and never calls the Storage API.
6. Downloads use the existing contract, unchanged: `GET /api/v1/documents/{id}/download-url` returns `{url, expiresAt}`. Absent, cross-user, or `deleting` → `404`; `pending`/`processing`/`failed` → `409 document_not_ready`; only `ready` is downloadable; the URL is 60 seconds with `Content-Disposition: attachment`; the response is `Cache-Control: no-store`; the URL is never logged or returned in an error.
7. `SIGNED_URL_TTL_SECONDS` remains `int`, default `60`, validation `30–300` (`api-contracts.md` §10).
8. The service role remains restricted to the allowed uses in `authentication-and-authorization.md` §5: migrations/schema/RLS, bucket administration, signed-URL creation **after** an ownership and status check, and one-off approved repair. It remains forbidden for user-scoped `documents`, `document_chunks`, `conversations`, or `messages` queries, and for bypassing RLS "because the API already checked".

### Why this shape

- **Deny-by-default beats a partially used policy.** With zero policies, a direct `authenticated` or `anon` Storage read returns no rows, not a folder-scoped subset. The measured state already has zero policies; Option A makes that intentional rather than accidental.
- **One authorization authority.** The backend already owns identity (`sub`), document status, and the path. A policy would be a second, divergent copy of that logic, expressed in SQL, for a flow that does not exist.
- **No credential dependency on platform roles.** Options B and C both require access the project does not hold and cannot express in a migration.
- **No path semantics to get wrong.** `storage.foldername` returns `[]` for a root file and can produce `""` for a doubled slash. Removing the policy removes that edge-case surface from the database. After the removal, nothing in the schema calls `storage.foldername`; the path convention is enforced by the backend and by the `documents.storage_path` check constraint.
- **The bucket insert is still reproducible.** Migrations 1–8 remain a complete, ordered set once statement 2 is removed.

### Repository changes this implies

| File | Change | Status |
| --- | --- | --- |
| `supabase/migrations/20261128120700_storage.sql` | Remove only the `create policy` statement; retain the bucket insert; update the header comment so it no longer describes a policy that does not exist. | Proposed — requires separate authorization |
| `docs/milestone-1-database-foundation-plan.md` Step 7 and the C5 row | Stop requiring a policy; require a zero-policy assertion instead. | Updated 2026-12-01 |
| `docs/architecture/database-design.md` §10, §11, §12 | Remove the policy block; state zero policies; mark the local run as pre-ADR-0003. | Updated 2026-12-01 |
| `docs/architecture/security-design.md` §4, §6, §15 | Remove "the `authenticated` storage SELECT policy is a future-path guard"; add signed-URL and application-only authorization residual risks. | Updated 2026-12-01 |
| `docs/architecture/architecture-decisions.md` D9, H4 | Record that storage isolation is backend-only with zero policies. | Updated 2026-12-01 |
| `docs/architecture/authentication-and-authorization.md` §6, §7 | State that no storage policy exists and this endpoint is the only download path. | Updated 2026-12-01 |
| `docs/architecture/api-contracts.md` §4.6 | State that no client storage policy exists. | Updated 2026-12-01 |
| `docs/architecture/system-overview.md` §10 | Invariant 7 records no client storage policy. | Updated 2026-12-01 |
| `docs/test-evidence/m1-migration-apply/sql/30_structure.sql` | **Do not edit.** It asserts that the policy exists. A new evidence run must assert the new state. | Historical — immutable |

## 7. Security consequences and residual risks

| Risk | Consequence | Status / mitigation |
| --- | --- | --- |
| A signed URL is a bearer credential. | Anyone who obtains it can download the object until it expires, regardless of JWT or session state. It can persist in browser history, proxy logs, `Referer` headers, screenshots, or a shared clipboard within the TTL. | 60-second TTL, `Cache-Control: no-store`, `Content-Disposition: attachment`, no logging, frontend opens with `noopener,noreferrer`. Residual risk accepted. |
| Service-role compromise. | Full read/write access to every object in the project, bypassing RLS and any future policy. | Server-only secret, environment/secret manager, rotation on exposure, code review treats a missing `user_id` filter as a security defect. This ADR does not reduce the blast radius. |
| No malware scanning. | A malicious upload can be stored and later downloaded by its owner. | Out of scope for v1; downloads are attachments; trusted-users/private-beta assumption recorded in `security-design.md` §5, §15. |
| No per-object audit trail. | Object reads and signed-URL issuance are not attributable after the fact beyond application logs (which must not contain the URL). | Application-level structured logging by document ID and user hash; a full audit pipeline is O7/O18. |
| No direct-read path exists. | Any future browser read of Storage needs a new migration + policy + ADR. It cannot be added by flipping a flag. | Deliberate. Documented cost of Option A. |
| Zero policies with broad grants. | `authenticated` and `anon` keep table and column privileges but see no rows. A future engineer may read the grants and assume access works, or read a stale document and assume a policy exists. | This ADR and the migration comment are the correction. Phase A of the implementation plan adds a local assertion that `pg_policies` contains zero rows for `storage.objects`; no such test exists today. |
| Account-deletion sweep remains open. | Deleting an `auth.users` row cascades database rows but leaves Storage objects behind. | Recorded gap O11/AUTH5; §10. Not implemented. |
| Signing and Storage API behavior is unverified. | URL format, expiry enforcement, `Content-Disposition`, and the status code returned for a policy-denied direct read are all unmeasured. | R3 Stage 2 and the Phase C integration tests; §12, §13. |
| Orphan object on a crash between upload and row insert. | An object exists with no `documents` row and therefore no owner-visible reference. | Best-effort delete on DB failure; crash window recorded in D9; no reconciliation in v1. |
| Path convention now has no database-side second control. | The `documents.storage_path` check constrains rows, not bucket contents. An object written outside the API is unconstrained. | Backend-only writes; direct client writes remain disabled; service-role code constructs paths from generated UUIDs. |
| `postgres` retains `BYPASSRLS` and full grant option on the Storage tables. | An operator or migration path can read object rows without a policy. | Pre-existing platform posture, unchanged by this ADR. Not a new exposure, and not a substitute for a policy. |

## 8. Signed URL expiry and bearer-token handling

- **TTL:** `SIGNED_URL_TTL_SECONDS` is `int`, default `60`, validated `30–300`. The default is the v1 contract; raising it widens the bearer window linearly.
- **Transport:** the URL appears only in the `200` response body of `GET /api/v1/documents/{id}/download-url`. It is never placed in a redirect, a link in an email, a query string of the application, analytics, or a `Location` header.
- **Caching:** `Cache-Control: no-store` on the response. The frontend must not persist the URL in `localStorage`, a service worker cache, or component state beyond the navigation that uses it.
- **Logging:** the URL, its token, and the `storage_path` are excluded from application logs, access logs, error details, and crash reports. A log-capture test asserts this (§12).
- **Referrer:** the frontend opens the URL with `noopener,noreferrer` so the URL is not sent as a `Referer` to the Storage origin or anywhere else.
- **Revocation:** there is none per URL. Document deletion deletes the object; the URL then fails, but an already-issued URL for a different object cannot be invalidated before expiry. Expiry is the only control.
- **Expiry enforcement** happens in Supabase Storage, not in the backend. The exact error and status returned for an expired URL are **unverified**; the frontend needs a recoverable path (re-request the URL, then show `storage_unavailable` if that also fails).
- **Clock skew** between the backend, Storage, and the browser is unmeasured. `expiresAt` must be treated as informational, not as an authorization check the client performs.

## 9. Backend authorization requirements

These are invariants for any implementation of the download and upload paths. They are not implemented today.

1. **Identity:** `user_id` comes only from the verified JWT `sub`. No body, query, path, or header value can override it.
2. **Lookup:** load the document by `(id, user_id)` using an explicit column list. Absent, cross-user, or `deleting` → `404` with the same message. Cross-user is never `403`, because that would confirm existence.
3. **Status gate:** only `ready` is downloadable. `pending`, `processing`, and `failed` → `409 document_not_ready` with `{status}`.
4. **Path source:** `storage_path` is read from the database row. It is never accepted from the client, and it is never returned by any API response.
5. **Service-role sequencing:** the service role is used only **after** steps 1–3 succeed. The check is in the request path, not in a comment.
6. **Service-role scope:** allowed uses are exactly those in `authentication-and-authorization.md` §5. A service-role query over user-owned tables remains forbidden.
7. **No policy dependency:** the service role bypasses storage RLS, so the storage policy layer does not participate in this path and authorization is entirely application-level. A direct client read is a different path: with zero policies, RLS denies it. That split is the accepted trade-off of Option A, not an oversight.
8. **Upload path:** the backend generates `document_id` and an object UUID, then writes `{user_id}/{document_id}/{uuid}.{ext}`. The filename is never a path component. Segments must be non-empty; leading slashes, doubled slashes, and `..` must be rejected before any Storage call.
9. **Upload ordering:** object first, then the `documents` row. On a DB insert failure, delete the object best-effort. On a Storage failure, create no row. Direct frontend writes stay disabled; no `INSERT`/`UPDATE`/`DELETE` policy exists for `authenticated`.
10. **Error hygiene:** no bucket internals, object path, signed URL, or Storage error text reaches the client. Failures map to the existing catalog codes: `storage_unavailable`, `storage_cleanup_pending`, `document_not_ready`, `document_not_found`.

## 10. Account deletion and Storage cleanup

Deleting a row in `auth.users` cascades `documents`, `document_chunks`, `conversations`, and `messages`. It does **not** delete Storage objects. The recorded gap is O11 in the open-decision register and AUTH5 in `authentication-and-authorization.md` §11.

The structural problem is ordering: `documents.storage_path` is the only index of object keys, and the cascade destroys it. Two designs are possible, and neither exists:

| Approach | Sketch | Cost |
| --- | --- | --- |
| Capture paths before the cascade | A pre-delete hook or a durable record of `(user_id, storage_path)` written before `auth.users` deletion, drained by a sweep. | Needs a new table or an outbox, a migration, and an ordering guarantee that survives a crash. |
| Prefix reconciliation | List objects under `{user_id}/` with the service role and delete them. | Needs a Storage list operation, pagination, and a rate/bound policy. A list call is a new Storage API surface, so its behavior must be verified. |

Both require the service role, which is permitted for bucket administration. Neither is implemented, and this ADR does not choose between them. Until one is built and tested, account deletion leaves objects behind. Do not describe account-deletion cleanup as complete.

Document deletion (not account deletion) is specified and retains its ordering (see §11 and the existing contracts): redact citation snippets and set `deleting` in T1, then delete the object, then delete the row.

## 11. Migration and rollback implications

- **Nothing is applied.** Migration 8 has been applied to no environment. Nothing has been applied to Supabase. The local R2 runs used stubs (`docs/test-evidence/m1-migration-apply/sql/00_stubs.sql`), not a deployment, and the local stub owns `storage.objects`, which is exactly the condition that masks live ownership.
- **Editing is permissible only as a separate authorized change.** Because the file is unapplied, removing the policy statement is a legal edit rather than a new forward migration. It still requires explicit authorization; this ADR does not grant it.
- **If migration 8 has been applied in any environment**, add a forward migration instead of editing. Check the migration history before any edit. (The Supabase CLI migration-history table is not exercised by any local harness, and its state on the project is unverified because nothing has been applied.)
- **Rollback:** dropping an empty bucket is safe. At inspection the bucket had 0 objects, but that is a point-in-time measurement, not a guarantee. There is no policy to drop, because none was ever created live.
- **Local evidence invalidation:** `docs/test-evidence/m1-migration-apply/sql/30_structure.sql` asserts that `documents_storage_owner_select` exists. After the edit, that assertion must fail. The historical evidence package must **not** be rewritten; a new local evidence run with the new expected state is required.
- **Ordering:** the bucket insert must still precede any future policy. If a direct-read path is ever approved, the policy must be created by the table owner (Option B) or the ownership model must change; neither is decided here.

## 12. Testing requirements

Classes: **Unit** (no I/O), **API/integration** (fakes for Storage and Gemini), **Live Supabase** (R3 Stage 2, explicit opt-in).

| # | Test | Class | Expected |
| --- | --- | --- | --- |
| T1 | User A requests a URL for User B's document | API/integration | `404 document_not_found`; the fake Storage client records zero calls |
| T2 | No `Authorization` header | API/integration | `401 unauthorized` |
| T3 | `pending`, `processing`, `failed` document | API/integration | `409 document_not_ready` with `{status}` |
| T4 | `deleting` document | API/integration | `404 document_not_found` |
| T5 | Expired signed URL | Live Supabase | Storage rejects the request; exact status recorded |
| T6 | Anonymous read of the bucket | Live Supabase | Not publicly readable |
| T7 | Direct `authenticated` read under zero policies | Live Supabase | No rows / denied; note the SQL-level result (zero rows) differs from the HTTP-level result |
| T8 | Frontend production bundle scan | Integration (build) | No backend secret, no `SUPABASE_SECRET_KEY`, no service-role token |
| T9 | Log capture across success and failure | API/integration | No signed URL, token, or `storage_path` in any log record |
| T10 | Download response headers | API/integration | `Cache-Control: no-store`; the signed URL is issued with `Content-Disposition: attachment` (Storage-side header verified live in Phase G, step 6) |
| T11 | Storage delete fails during document deletion | API/integration | `503 storage_cleanup_pending` with `Retry-After: 5`; row stays `deleting`; citations already redacted; reconciliation then succeeds |
| T12 | Delete during ingestion | API/integration | `202`; worker's fenced commit fails; no orphan chunks |
| T13 | Path construction | Unit | Rejects empty segment, leading slash, doubled slash, and `..`; accepts only `{uuid}/{uuid}/{uuid}.{ext}` |
| T14 | `SIGNED_URL_TTL_SECONDS` validation | Unit | `60` accepted; `29` and `301` rejected |

Tests T1–T4, T8–T14 must run in the default suite without network. T5–T7 are live-only and skipped unless explicitly enabled.

## 13. Remaining limitations — nothing implemented

- No migration was edited or applied.
- No role, grant, policy, or bucket was created or changed.
- No Storage API was called; no signed URL was generated.
- No backend endpoint was implemented; `GET /api/v1/documents/{id}/download-url` is a contract only.
- No live cross-user isolation test was performed.
- Gate G1 has not been requested or passed.
- The `42501` failure is predicted, not observed. The Supabase CLI's per-migration transaction behavior is not measured.
- The local stub already masks the ownership problem; a local green run must not be read as evidence that the live policy path works.
- `storage.foldername` no longer has a consumer after the policy is removed; its measured semantics remain in the evidence for a future policy decision only.
- R3 is **not** resolved. Status: **"Architecture decision approved; implementation and live verification pending."**

## Status of this record

The decision is **Accepted** on 2026-12-01. The migration edit, backend code, signed-URL path, upload path, deletion path, tests, and live verification are **not started**. This record is documentation and planning authorization only; it does not authorize any command against a database or Storage.
