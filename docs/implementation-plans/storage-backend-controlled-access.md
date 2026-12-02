# Implementation plan — private Storage with backend-controlled access

- **Status:** Proposed. **Nothing in this plan is authorized to execute.** See the authorization gate in §1.
- **Date:** 2026-12-01
- **Decision record:** `docs/adr/0003-private-storage-backend-controlled-access.md` (Accepted 2026-12-01)
- **Scope:** migration 8 revision, backend authorization, signed-URL issuance, upload, deletion, tests, and deployment verification for Supabase Storage.
- **Current state:** migration 8 is authored but unapplied everywhere; no bucket, policy, object, endpoint, or test exists for this flow. R3 Stage 1 is complete; R3 Stage 2 is blocked.

## 1. Authorization gate

None of phases A–G is authorized by this document. Each phase requires explicit user milestone authorization before any file, database, or Storage change. Three separate approvals exist and must not be conflated:

| Approval | Covers | Not covered |
| --- | --- | --- |
| Documentation and planning (granted 2026-12-01) | This plan, ADR 0003 | Any edit, command, or deployment |
| Migration edit authorization | Phase A only | Applying the migration |
| Milestone apply authorization | Phase G apply steps | Code in phases B–F |

A migration edit needs its own authorization because it changes an artifact whose evidence package already asserts the old state (`docs/test-evidence/m1-migration-apply/sql/30_structure.sql`). Applying migrations needs a further authorization because it mutates the Supabase project.

## 2. Current state

| Item | State | Evidence |
| --- | --- | --- |
| `storage.objects` / `buckets` owner | `supabase_storage_admin` | R3 Stage 1, measured |
| `postgres` ownership path | none (`is_owner=false`, no membership, no `SET ROLE`, not superuser) | R3 Stage 1, measured |
| Live buckets / objects / policies | 0 / 0 / 0 | R3 Stage 1, measured |
| Migration 8 | authored, unapplied | repository; no apply evidence |
| Local apply evidence | passes against stubs that own `storage.objects` | `docs/test-evidence/m1-migration-apply/` |
| Backend Storage code | none | `backend/` contains the Task 1 shell only |
| `GET /api/v1/documents/{id}/download-url` | contract only | `api-contracts.md` §4.6 |
| Account-deletion sweep | open (O11/AUTH5) | `security-design.md` §6, §15 |

## 3. Order and dependencies

```mermaid
flowchart LR
  A["A · migration 8 revision"] --> D["D · upload"]
  B["B · backend authorization"] --> C["C · signed URL"]
  B --> D
  B --> E["E · deletion"]
  C --> D
  C --> E
  D --> E
  C --> F["F · security and integration tests"]
  D --> F
  E --> F
  A --> G["G · deployment and verification"]
  B --> G
  F --> G
```

| Order | Phase | Can start when | Rationale |
| --- | --- | --- | --- |
| 1 | A and B | in parallel | A is a migration text change; B is backend code against fakes. Neither blocks the other. |
| 2 | C | B merged | Signing must sit behind the authorization decision, not beside it. |
| 3 | D | A (for live), B, C | Upload reuses the Storage adapter introduced in C and needs the bucket in a real environment. |
| 4 | E | B, C, D | Deletion needs uploaded fixtures and the same adapter. |
| 5 | F | C, D, E | Tests cover the completed surfaces. |
| 6 | G | A–F | Apply and live verification are last and separately authorized. |

`C → D` is a code-sharing dependency (one adapter), not a functional one. Upload does not need a signed URL.

## 4. Phase A — Migration 8 revision proposal

**Objective.** Produce a reviewed diff for `supabase/migrations/20261128120700_storage.sql` that keeps the private bucket insert and removes only the policy creation. Do not apply it.

**Owner:** `database-specialist`. **Reviewer:** `rag-architect` (contract compliance), project manager (approval).

**Steps.**

1. **Check migration history first.** Confirm that migration 8 has been applied to no environment: nothing applied to Supabase (recorded in ADR 0003 §11), and the local runs used stubs. If any environment has it applied, stop and propose a forward migration instead of an edit.
2. **Propose the diff.** Delete the `create policy documents_storage_owner_select ...` statement (currently lines 22–27). Keep the `insert into storage.buckets` statement unchanged, including `public = false` and `on conflict (id) do nothing`.
3. **Rewrite the header comment.** Remove the claims about a SELECT policy and a "defense-in-depth read policy". State that the bucket is private, that no storage policy exists by design, and that access is backend-only. Keep the note that the service role bypasses storage RLS and that the backend must enforce the path convention.
4. **Confirm nothing else moves.** No change to `public`, bucket name, `on conflict` clause, grants, role memberships, ownership, extensions, or any other migration file.
5. **Write the new expected-state assertions** for a future evidence run: bucket exists with `public = false`; `select count(*) from pg_policies where schemaname = 'storage' and tablename = 'objects'` returns 0; no `INSERT`/`UPDATE`/`DELETE` policy exists.
6. **Do not run anything.** The output of this phase is a diff and an assertion list, not an applied state.

**Dependencies:** none. **Not dependent on:** phases B–F.

**Acceptance criteria.**

- The diff touches only the policy statement and comments.
- `public` remains `false`; the bucket insert is byte-identical apart from comment context.
- The file remains re-runnable (`on conflict do nothing`).
- No new grant, membership, `SECURITY DEFINER` function, or policy is introduced.
- The replacement assertion list is written down and references a **new** evidence package.
- The historical package `docs/test-evidence/m1-migration-apply/` is untouched.

**Verification evidence (after authorization only).**

- `git diff` equivalent showing one statement removed and comments changed. The repository is not a git repo, so record a before/after copy hash or a unified diff in the task report.
- A new local run in a disposable PostgreSQL 17 + pgvector instance: migrations 1–8 apply with zero errors; the bucket row exists with `public = false`; zero storage policies. A second run of migration 8 is a no-op (`on conflict do nothing`); the eight-file set is **not** rerunnable as a unit — R2 measured six of the eight failing on rerun.
- Statement that the local stub owns `storage.objects` and therefore proves SQL validity only, not live privilege.

**Do not.**

- Do not apply the migration.
- Do not change `public` to `true` or drop the bucket.
- Do not add a policy "for later", a conditional policy, or a `DO` block that swallows `42501`.
- Do not add grants or role memberships, especially not `supabase_storage_admin` to `postgres`.
- Do not edit `docs/test-evidence/m1-migration-apply/sql/30_structure.sql` or any historical evidence.
- Do not reorder migrations or rename the file.

## 5. Phase B — Backend authorization

**Objective.** Make the backend the single authority for whether a caller may reach a document, with no Storage call on a denied path.

**Owner:** `backend-specialist`.

**Steps.**

1. Add a repository method that loads a document by `(id, user_id)` with an explicit column list. Return `None` for absent and cross-user alike.
2. Exclude `deleting` from `GET` and `download-url` lookups. Include it only in the `DELETE` lookup, where it triggers the idempotent `202` path.
3. Add a service-level decision that maps: absent/cross-user/deleting → `404 document_not_found`; `pending`/`processing`/`failed` → `409 document_not_ready` with `{status}`; `ready` → allow.
4. Derive `user_id` from the verified JWT `sub` only. No request field may supply it.
5. Structure the call so authorization completes before any Storage adapter call. A denial must not construct a path, sign, or query Storage.
6. Keep this path on the `app_user` pool. Do not use the service role for the lookup.

**Dependencies:** none beyond the Task 1 backend shell.

**Acceptance criteria.**

- The 401 / 404 / 409 matrix matches `api-contracts.md` §4.6 exactly.
- A cross-user request returns the same body as an absent document.
- No response model contains `storage_path`.
- A denied request performs zero Storage client calls (asserted with a fake that records calls).
- No service-role connection is used in the lookup or authorization step.

**Verification evidence.**

- `pytest backend/tests` (unit and API/integration suites as they are added) covering T1–T4 (see §11).
- OpenAPI document lists `401`, `404`, `409`, `503` for the endpoint.
- A grep of the route/service module shows no `503`-handling branch before the authorization return.

**Do not.**

- Do not return `403` for cross-user access; it confirms existence.
- Do not read the document with the service role "just to check".
- Do not depend on a storage policy for authorization.
- Do not add a second endpoint or an admin override.
- Do not accept `user_id`, `path`, or `bucket` from the client.

## 6. Phase C — Signed URL workflow

**Objective.** Implement `GET /api/v1/documents/{id}/download-url` exactly as contracted, with a 60-second default and no URL leakage.

**Owner:** `backend-specialist`. **Contributing agent:** `frontend-specialist` (client consumption).

**Steps.**

1. Introduce one Storage adapter interface with `create_signed_url(object_path, ttl_seconds, download_filename) -> {url, expires_at}`. All Storage calls go through this adapter; no other module imports the Storage client.
2. Read `SIGNED_URL_TTL_SECONDS` from validated settings: `int`, default `60`, range `30–300`. Do not hard-code `60` in the handler.
3. After Phase B authorization returns a `ready` document, read `storage_path` from that row and request the URL against the private bucket `documents`. Never accept a path or bucket from the request.
4. Set `Cache-Control: no-store` on the response. Return `200 {url, expiresAt}`.
5. Map adapter failure to `503 storage_unavailable`. Do not include the URL, path, bucket, or provider message.
6. Log `document_id`, hashed `user_id`, duration, and outcome. Never log the URL, token, path, or bucket.
7. Frontend: call the endpoint, open the URL with `noopener,noreferrer`, do not store it, and handle `404`/`409`/`503` with the catalog messages.

**Dependencies:** Phase B.

**Acceptance criteria.**

- Response shape is `{url: string, expiresAt: string}`. `expiresAt` is an RFC 3339 UTC timestamp (format is a proposal; see §12).
- TTL comes from settings; `29` and `301` are rejected at startup (T14).
- `Cache-Control: no-store` is present on success and on errors.
- A captured log stream contains no URL substring for either the success or the failure path.
- Frontend does not write the URL to `localStorage`, `sessionStorage`, a service worker cache, or `window.name`.

**Verification evidence.**

- API/integration tests T9 and T10 with a recording fake.
- Frontend unit test asserting no storage write and `noopener,noreferrer` on the anchor.
- OpenAPI example contains a placeholder URL, never a real one.

**Do not.**

- Do not add a proxy/stream endpoint, a redirect, or a permanent public URL.
- Do not raise the TTL above 300 or default it above 60.
- Do not put the URL in an error envelope, a `Location` header, an HTML page, or a log line.
- Do not call Storage from the browser.
- Do not change the endpoint path or status codes.

## 7. Phase D — Upload workflow

**Objective.** Backend-only upload with generated paths, correct ordering, and cleanup on failure.

**Owner:** `backend-specialist`. **Contributing agent:** `frontend-specialist` (upload UI).

**Steps.**

1. Generate `document_id` and an object UUID server-side. Build `{user_id}/{document_id}/{uuid}.{ext}` with a lowercased extension.
2. Validate the path builder: every segment non-empty and UUID-shaped where required; reject leading slash, doubled slash, and `..` before any Storage call (T13).
3. Keep the display filename out of the path. Sanitize it for display only.
4. Enforce the existing upload validation: extension, canonical MIME, magic/container, 20 MiB stream cap, SHA-256, duplicate lookup.
5. Upload the object with the service role. Then insert the `documents` row as `pending`. On DB failure, delete the object best-effort. On Storage failure, create no row.
6. On a unique-constraint race, delete the just-uploaded object and return `409 duplicate_document`.
7. Schedule ingestion after commit. A scheduling failure is logged; the response stays `201`.
8. Frontend: `multipart/form-data` POST to `/api/v1/documents`; no Storage call, no publishable-key storage write.

**Dependencies:** Phase A (bucket exists in a live environment), Phase B (identity), Phase C (shared adapter).

**Acceptance criteria.**

- The fake Storage client records upload before row insert, and records a delete when the row insert is forced to fail.
- No request field can influence the object path.
- T13 rejects all four malformed shapes.
- No `INSERT`/`UPDATE`/`DELETE` storage policy is added for `authenticated`.
- The upload response never contains `storage_path`.

**Verification evidence.**

- Unit tests T13; integration tests for ordering and cleanup with injected DB and Storage failures.
- A schema assertion that the `documents.storage_path` prefix check is present and that the API response model omits the column.
- Live smoke in Phase G: one upload, object present under the expected prefix.

**Do not.**

- Do not accept a client-supplied path, bucket, or filename-as-path.
- Do not insert the row before the object.
- Do not enable direct frontend writes or add a write policy.
- Do not add a queue; ingestion stays a FastAPI background task.
- Do not change the 20 MiB limit or the MIME allowlist.

## 8. Phase E — Deletion workflow

**Objective.** Implement the privacy-forward deletion ordering with reconciliation, without a queue.

**Owner:** `backend-specialist`. **Reviewer:** `database-specialist` for the SQL and RLS interaction.

**Steps.**

1. T1: `SELECT ... FOR UPDATE` the owned document; absent or cross-user → `404`. Set `status='deleting'`, clear `error_code`/`error_message`, and redact matching citation snippets to `[source deleted]` in the same transaction.
2. Commit T1 before any Storage call.
3. Delete the object with the service role. Not-found counts as success.
4. T2: delete the row; chunks cascade. Return `204` when no ingestion was in flight, `202` when it was.
5. Storage failure: keep `deleting`, return `503 storage_cleanup_pending` with `Retry-After: 5`.
6. DB failure after Storage deletion: keep `deleting`; reconciliation treats the missing object as success and deletes the row.
7. A repeat `DELETE` on a `deleting` row retries cleanup and returns `202`.
8. Reconciliation selects `deleting` rows and retries Storage, then deletes the row.

**Dependencies:** Phase B, Phase C, Phase D (fixtures).

**Acceptance criteria.**

- Citation redaction is committed before the first Storage call (T11 asserts ordering).
- `503 storage_cleanup_pending` carries `Retry-After: 5` and the row remains `deleting`.
- A subsequent reconciliation run deletes the row and the object.
- Deleting during ingestion returns `202` and leaves no chunks (T12).
- The endpoint is idempotent for a `deleting` row.

**Verification evidence.**

- Integration tests with the fake Storage client failing at each step: before delete, during delete, and after delete but before T2.
- A direct SQL check after T12 that `count(*) from document_chunks where document_id = ...` is 0.

**Do not.**

- Do not delete the row before the object, or skip redaction to save a round trip.
- Do not return `500` for a Storage failure; use the catalog code.
- Do not add a queue, outbox, or cron dependency for reconciliation.
- Do not change the `documents.status` enum.
- Do not implement account deletion here; it remains open (§12).

## 9. Phase F — Security and integration tests

**Objective.** Turn the §10 requirements of ADR 0003 into a deterministic suite plus a recorded live procedure.

**Owner:** `qa-security-reviewer` (read-only). Test code is authored by the owning specialist (`backend-specialist` or `frontend-specialist`) under project-manager assignment; QA does not modify application code.

**Steps.**

1. Map T1–T14 (§11) to concrete test files. Unit tests live in `backend/tests/unit/`; API/integration tests in `backend/tests/integration/`; frontend tests in `frontend/src/**`.
2. Keep the default suite offline: no real Storage, no real Supabase, no real Gemini. Live cases are marked and skipped unless an explicit flag is set.
3. Add the bundle scan: fail the build if `SUPABASE_SECRET_KEY`, a service-role token, or a database DSN appears in `frontend/dist`.
4. Add the log-capture test across success, denial, and provider failure.
5. QA reviews the diff against ADR 0003 §9 and records pass/fail per test ID. A missing test is a finding, not a note.

**Dependencies:** Phases C, D, E.

**Acceptance criteria.**

- T1–T4, T8–T14 pass locally with zero network access.
- T5–T7 have a written, opt-in live procedure with expected results and a place to record the actual outcome.
- No test asserts on a signed URL value; tests assert on shape, headers, and absence from logs.
- QA report lists each test ID with pass/fail/not-run.

**Verification evidence.**

- `pytest backend/tests` output with counts.
- `npm run typecheck`, `npm run lint`, `npm test`, `npm run build` output in `frontend/`.
- Bundle grep result.
- QA report path and summary in `docs/security-audit-remediation.md` (R3 row) — updating that tracker is a separate task.

**Do not.**

- Do not call live Supabase in the default suite.
- Do not weaken an assertion to make a test pass; report the failure.
- Do not let QA edit application code without explicit scope change.
- Do not mark a test "covered" because a similar one exists elsewhere.

## 10. Phase G — Deployment and migration verification

**Objective.** Apply and verify the design on a real environment, once authorized, without assuming the local stub result transfers.

**Owner:** `database-specialist`. **Contributing agents:** `backend-specialist` (R3 Stage 2 driver), `qa-security-reviewer` (read-only evidence review).

**Steps.**

1. **Pre-flight.** Confirm the migration history of the target. If migration 8 is present in any environment, apply the forward-migration path from ADR 0003 §11 instead of the edited file. Record the decision.
2. **Clean environment.** On a disposable PostgreSQL 17 + pgvector instance, apply migrations 1–8 in order. Assert: zero errors; bucket `documents` exists with `public = false`; zero policies in schema `storage`. Re-running migration 8 is a no-op; re-running the eight-file set is **not** (R2 measured six of eight failing). State explicitly that the stub owns `storage.objects`, so this proves ordering and SQL validity only.
3. **Existing project.** Apply migrations 1–8 in order, recording every command and result. Then verify: extension version, role attributes, forced RLS, grant matrix, cross-user matrix, and the bucket row.
4. **Private-bucket verification.** `select id, name, public from storage.buckets where id = 'documents'` returns `public = false`. An unauthenticated object request fails. No object is reachable without a signed URL.
5. **Direct-read denial.** With a real `authenticated` JWT, attempt a direct Storage read of another user's object. Record the exact status and body. Under zero policies the expected result is denial; the SQL analogue is zero rows. Neither has been observed through the Storage API.
6. **R3 Stage 2.** Two real users. User A's object exists under A's prefix. B's direct read fails. B's `GET /documents/{A}/download-url` returns `404` and makes no Storage call. A's request returns a URL that downloads the correct bytes with an attachment disposition. Re-request after expiry: the URL fails and a fresh request succeeds.
7. **Rollback and recovery.** Dropping the bucket is safe only while empty; verify the object count before any drop. There is no policy to drop. Exercise reconciliation for a `deleting` row. Record the restore path for a bucket dropped in error; it is re-created by the migration, and objects are not recoverable from it.
8. **Gate G1.** Remains blocked. G1 requires every post-apply check recorded and R3 closed. This plan does not request it.

**Dependencies:** Phases A–F.

**Acceptance criteria.**

- Every step produces a recorded artifact under `docs/test-evidence/` in a new package.
- The live result for direct `authenticated` reads, expired URLs, and `Content-Disposition` is recorded as observed, not predicted.
- No policy exists in `storage` after apply, and that is asserted rather than assumed.
- G1 status is recorded as still blocked, with the remaining blockers named.

**Verification evidence.**

- Migration apply log with statement-level output.
- `pg_policies` count query result for schema `storage`.
- Bucket privacy query result.
- Two-user Storage API transcript (sanitized; no object contents, no project reference).
- Reconciliation log for a forced `deleting` row.

**Do not.**

- Do not apply without explicit milestone authorization and a successful Phase A review.
- Do not create the policy as the owner role as a "temporary" measure.
- Do not grant membership to `postgres`.
- Do not use a local stub result as evidence of live ownership behavior.
- Do not record object names, contents, or the project reference in evidence.
- Do not claim G1 passed.

## 11. Test IDs

| ID | Case | Class |
| --- | --- | --- |
| T1 | User A requests a URL for User B's document → `404`, no Storage call | API/integration (fakes) |
| T2 | Unauthenticated request → `401` | API/integration (fakes) |
| T3 | `pending`/`processing`/`failed` → `409 document_not_ready` | API/integration (fakes) |
| T4 | `deleting` → `404` | API/integration (fakes) |
| T5 | Expired URL fails | Live Supabase (R3 Stage 2) |
| T6 | Bucket is not publicly readable | Live Supabase (R3 Stage 2) |
| T7 | Direct `authenticated` read returns no rows under zero policies | Live Supabase (R3 Stage 2) |
| T8 | Frontend bundle contains no backend secret | Integration (build) |
| T9 | No signed URL, token, or `storage_path` in logs | API/integration (fakes) |
| T10 | `Cache-Control: no-store`; attachment disposition | API/integration (fakes), live for T5 |
| T11 | Cleanup failure → `503`, then reconciliation succeeds | API/integration (fakes) |
| T12 | Delete during ingestion → `202`, no orphan chunks | API/integration (fakes) |
| T13 | Path rejects empty, leading slash, doubled slash, `..` | Unit |
| T14 | `SIGNED_URL_TTL_SECONDS` bounds `30–300` | Unit |

## 12. Open items and unverified assumptions

| # | Item | Why it matters | Owner |
| --- | --- | --- | --- |
| O-1 | `expiresAt` wire format (proposal: RFC 3339 UTC) | The architecture docs name the field but not its format; clients need one. | `rag-architect` / `backend-specialist` |
| O-2 | Reconciliation interval and trigger for `deleting` rows | The contract requires reconciliation but does not fix a schedule. | `backend-specialist` |
| O-3 | Account-deletion storage sweep (O11/AUTH5) | `auth.users` cascade destroys `documents.storage_path`; a sweep needs captured paths or prefix listing. Neither exists. | `backend-specialist` / `database-specialist` |
| O-4 | Storage API error for a policy-denied direct read | Measured SQL shows zero rows; the HTTP mapping is unverified. | `database-specialist` |
| O-5 | Expired-URL status and recovery path | The frontend needs a deterministic retry response. | `backend-specialist` |
| O-6 | Supabase CLI per-migration transaction behavior | Assumed, not measured; it determines whether the bucket insert can survive a failed policy statement. | `database-specialist` |
| O-7 | Whether any environment has migration 8 applied | Determines edit vs forward migration. | `database-specialist` |
| O-8 | Stale architecture text that still describes the policy | **Resolved 2026-12-01** by the documentation pass: `database-design.md` §10/§11/§12, `security-design.md` §4/§6/§15, `architecture-decisions.md` D9/H4, `authentication-and-authorization.md` §6/§7, `api-contracts.md` §4.6, `system-overview.md` §10, and the milestone plan now record zero policies. | Project manager |

## 13. Summary for the project manager

| Phase | Owner | Deliverable | Hard stop |
| --- | --- | --- | --- |
| A | `database-specialist` | Reviewed diff removing only the policy statement | Do not apply |
| B | `backend-specialist` | Authorization decision returning 401/404/409 before any Storage call | Do not use the service role for lookup |
| C | `backend-specialist` (+ `frontend-specialist`) | `download-url` contract with 60-second TTL and no URL leakage | Do not log or error-echo the URL |
| D | `backend-specialist` (+ `frontend-specialist`) | Backend-only upload with generated paths and cleanup | Do not accept a client path |
| E | `backend-specialist` | T1/T2 deletion ordering with reconciliation | Do not delete the row before the object |
| F | `qa-security-reviewer` (read-only) | T1–T14 mapped, offline suite green, live procedure written | Do not touch live services by default |
| G | `database-specialist` | Apply and live verification evidence | G1 stays blocked |

The sequence is not authorized. Phase A and phase B can be requested together; phase G must not start before A–F are accepted and a separate apply authorization exists.
