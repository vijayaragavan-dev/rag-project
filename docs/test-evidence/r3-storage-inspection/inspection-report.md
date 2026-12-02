# R3 Stage 1 inspection report — live Storage ownership and policy creation

**Date:** 2026-12-01
**Audit item:** R3, Stage 1 (live Storage metadata)
**Result:** Stage 1 complete. **Migration 8 is not ready as authored. R3 Stage 2 is blocked.**

This report is derived from the sanitized evidence in [`evidence/`](evidence/) and the query index in [`evidence/07-query-index.txt`](evidence/07-query-index.txt). It does not apply anything to Supabase and does not call the Storage API.

## 1. Scope

**In scope:**

- Ownership of `storage.objects` and `storage.buckets`.
- The live role graph around `postgres`, `supabase_admin`, and `supabase_storage_admin`.
- Existing buckets, objects, and Storage policies.
- The definitions of `auth.uid()` and `storage.foldername(text)`, because the migration policy depends on both.
- Whether migration 8 can create its policy under the measured role graph.

**Out of scope:**

- Storage API behavior and cross-user object isolation (Stage 2).
- Object contents, names, or paths.
- Applying migration 8 or any other migration.
- Dashboard/JWT signing configuration (C8).
- Performance, load, or timing.

## 2. Method and safety

Five read-only passes were used: `raw` (main), `extra`, `extra2`, `extra3`, and `extra4`.

- The session ran as `postgres` against the Supabase direct host on port 5432.
- `default_transaction_read_only=on` and `transaction_read_only=on` were confirmed in every pass; the main pass used an explicit `BEGIN READ ONLY`.
- The main driver rejects any statement that does not start with `SELECT`; no DDL, DML, `GRANT`, `REVOKE`, role switch, or temporary privilege probe was executed.
- No Storage API call was made.
- No object row (name/path) was read; bucket and object counts only.
- The DSN was read from the process environment and never printed or written. The project reference is not recorded in this package.

The complete statement set is in [`evidence/07-query-index.txt`](evidence/07-query-index.txt).

## 3. Environment

| Property | Measured value |
| --- | --- |
| Database / role | `postgres` / `postgres` |
| Server | PostgreSQL 17.12 (`server_version_num=170012`), aarch64 Linux |
| Port | 5432 |
| TLS | `ssl=true`, TLSv1.3, `TLS_AES_256_GCM_SHA384`, 256 bits |
| Recovery | `pg_is_in_recovery=false` |
| Read-only | `on` in every pass |
| `row_security` | `on` |
| Search path | `"$user", public, extensions` |

Target identity was re-checked at report time with URL parsing only, no connection: `host_kind=supabase_direct`, `ref_matches_documented_preflight=True`, `port_is_5432=True`, `sslmode_set=False`. The original `00-run-metadata.txt` target block was generator-asserted rather than captured; see §9.

## 4. Measured state

### 4.1 Schemas and Storage relations

| Schema | Owner |
| --- | --- |
| `auth` | `supabase_admin` |
| `extensions` | `postgres` |
| `public` | `pg_database_owner` |
| `storage` | `supabase_admin` |

The `storage` schema contains 10 relations, including `objects` and `buckets`. All 10 are owned by `supabase_storage_admin`. RLS is enabled on all 10 and forced on none.

`storage.objects` has 15 columns; `storage.buckets` has 14. The two tables have 8 constraints, 12 indexes, and 11 non-internal triggers between them. There are no rules.

### 4.2 Buckets, objects, and policies

| Item | Count |
| --- | --- |
| Buckets | **0** |
| Objects | **0** |
| Policies in `pg_policies` (schema `storage`) | **0** |
| Policies in `pg_policy` (schema `storage`) | **0** |
| `documents` bucket | absent |
| `documents_storage_owner_select` policy | absent |

The `documents` bucket and its policy do not exist today. The bucket insert and policy creation in migration 8 are both still pending.

### 4.3 Role graph

| Role | Superuser | `BYPASSRLS` | `CREATEROLE` | Can log in |
| --- | --- | --- | --- | --- |
| `postgres` | **false** | true | true | true |
| `supabase_admin` | **true** | true | true | true |
| `supabase_storage_admin` | false | false | true | true |
| `service_role` | false | true | false | false |
| `authenticated` | false | false | false | false |
| `anon` | false | false | false | false |
| `authenticator` | false | false | false | true |

`postgres` is a member of `anon`, `authenticated`, `authenticator`, and `service_role` with admin option, and a member of `supabase_privileged_role` with inheritance. It is **not** a member of `supabase_storage_admin` or `supabase_admin`:

```text
member_storage_admin = false
usage_storage_admin  = false
set_storage_admin    = false
member_supabase_admin = false
```

Ownership checks on both Storage tables:

```text
buckets: owner=supabase_storage_admin, is_owner=false, member_of_owner=false
objects: owner=supabase_storage_admin, is_owner=false, member_of_owner=false
```

`postgres` can select and insert into `storage.buckets` and select from `storage.objects` by privilege, and it can execute `storage.foldername(text)` and `auth.uid()`. Those privileges do **not** confer ownership.

### 4.4 Privileges

- Table ACLs grant `authenticated` and `anon` `arwd` (insert, select, update, delete) on `storage.objects` and `storage.buckets`. `service_role` has the full set, and `postgres` has the full set with grant option.
- Column-level grants are equally broad: `authenticated` has `SELECT`, `INSERT`, and `UPDATE` on all 15 `objects` columns and all 14 `buckets` columns (406 column-privilege rows in total).
- RLS is enabled on both tables with **zero policies**. A role without `BYPASSRLS` therefore sees no rows, regardless of its table or column grants. `postgres` and `service_role` bypass RLS, so their reads do not model what `authenticated` sees.

The broad grants are the platform default. They are not an ownership grant and they are not a substitute for a policy.

## 5. Why migration 8 fails as authored

`supabase/migrations/20261128120700_storage.sql` contains two statements:

```sql
insert into storage.buckets (id, name, public)
values ('documents', 'documents', false)
on conflict (id) do nothing;

create policy documents_storage_owner_select on storage.objects
  for select to authenticated
  using (
    bucket_id = 'documents'
    and (storage.foldername(name))[1] = auth.uid()::text
  );
```

PostgreSQL 17 requires the role creating a policy to own the table (superusers also pass the ownership check). `postgres` is neither the owner nor a superuser, and it has no membership path to `supabase_storage_admin`. The expected failure is:

```text
ERROR: must be owner of table objects
SQLSTATE: 42501
```

This SQLSTATE was **not executed** in Stage 1; it is the predicted result of the measured role graph and the PostgreSQL ownership rule. Under the per-file transaction used by the R2 harness (`psql --single-transaction`), and under the Supabase CLI's normal per-migration transaction, the preceding bucket insert rolls back with the failed policy. The CLI's transaction behavior was not measured here.

**Nothing has been applied.** No bucket and no policy exist in the project.

## 6. C5 reclassification

The earlier C5 probe recorded that `create policy` on `storage.objects` succeeded in a rolled-back transaction. That record did not include the execution role.

The current measurement makes success as `postgres` impossible:

- `postgres` is not the table owner (`is_owner=false`).
- `postgres` is not a member of the owner (`member_of_owner=false`).
- `postgres` cannot `SET ROLE` to the owner (`set_storage_admin=false`).
- `postgres` is not a superuser (`rolsuper=false`).

Three explanations remain, and the evidence cannot distinguish them:

1. The original probe ran as a different role, such as `supabase_admin` or the table owner.
2. The original probe ran against a local stub where the migration role owned `storage.objects`.
3. The original result was misrecorded.

The local stub blind spot is concrete: `docs/test-evidence/m1-migration-apply/sql/00_stubs.sql` creates `storage.objects` locally, and the local migration role owns it. That is why the R2 local apply and rerun matrix show migration 8 succeeding and the policy already existing on rerun. The local success does not model live ownership.

**Conclusion:** C5's old "verified" status is superseded. Policy creation on `storage.objects` is **unverified and currently blocked**. This is recorded in `docs/progress.md` and `docs/security-audit-remediation.md`.

## 7. Related measured contracts

### 7.1 `auth.uid()`

Measured definition:

```sql
select coalesce(
  nullif(current_setting('request.jwt.claim.sub', true), ''),
  (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')
)::uuid
```

Owner: `supabase_auth_admin`. `SECURITY DEFINER`: false. Volatility: `STABLE`. `EXECUTE` is granted to `PUBLIC`.

The function reads the legacy `request.jwt.claim.sub` first, then the JSON `request.jwt.claims->>'sub'`. Any component that sets JWT claims directly in a database session must set `request.jwt.claims` consistently; setting only the legacy key also works because of the fallback, but mixing the two across paths is a correctness risk. The backend currently derives the user ID from the verified JWT, not from SQL claims; this matters only if a future direct-DB RLS path is introduced.

### 7.2 `storage.foldername(text)`

Measured behavior:

| Input | Result |
| --- | --- |
| `11111111-.../22222222-.../33333333-....pdf` | `["11111111-...", "22222222-..."]` |
| `file.pdf` | `[]` |
| `user//file.pdf` | `["user", ""]` |
| `user/doc/file.pdf/` | `["user", "doc", "file.pdf"]` |
| `user/doc` | `["user"]` |

The function splits on `/` and drops the last segment. A root-level file returns an empty array, so `(storage.foldername(name))[1]` is `NULL` and the policy predicate is false. A leading slash or double slash can put an empty string in the first position. The backend must therefore enforce the `{user_id}/{document_id}/{uuid}.{ext}` convention itself and reject empty, leading, or doubled path segments. This is already the design intent in the migration comments; the measured behavior confirms the exact edge cases.

## 8. Evidence integrity

| Check | Result |
| --- | --- |
| Probe entries | 48 |
| Entries with `error=True` | 2 (both in `extra3`) |
| Entries with no error | 46 |
| Main pass (`raw`) | 27 entries, 0 errors |
| Failed probes relied on for conclusions | none |

The two failures are confined to the probe SQL: `has_function_privilege` was called with a function signature that does not exist, and a trigger-state query failed for a reason that was not captured. Neither result is used for a conclusion. The function-privilege probe was repeated successfully in `extra4`; the trigger state is also covered by the successful `extra2.storage_triggers` query. **The error text for the two failures is missing from the evidence**, and `07-query-index.txt` records only `error=True`. This does not affect the ownership or policy conclusions, but it is a real gap.

Other provenance notes:

- The `target` block in `00-run-metadata.txt` was asserted by the evidence generator, not captured from the run. The report-time URL check substantiates the booleans, but the original capture is weaker than the rest of the package.
- The main driver is not committed; only its SHA-256 is recorded. The full SQL is committed in `07-query-index.txt`.
- The inspection ran as `postgres` with `BYPASSRLS=true`. It does not measure what `authenticated` sees.
- No object names or paths were read. The evidence is counts and catalog metadata only.

## 9. Options to resolve the blocker

| Option | What it means | Trade-offs |
| --- | --- | --- |
| **A. Remove the policy from migration 8** (recommended for v1) | Migration 8 keeps only the private bucket insert. Access stays backend-only: ownership check, then a 60-second signed URL from the service role. Record an ADR. | The policy currently protects no active path; zero policies deny direct user access entirely, which is stricter than a per-user SELECT policy. The cost is that a future direct-read path needs a new, deliberate migration and policy. |
| B. Create the policy as the table owner | Keep the policy, but create it in a separate owner-run step as `supabase_storage_admin` or `supabase_admin` (dashboard SQL or a controlled runbook), not as `postgres`. | Preserves the policy, but breaks the "all schema in migrations" reproducibility and needs owner credentials or console access. The migration file cannot stay as authored. |
| C. Grant membership in the owner to `postgres` | `grant supabase_storage_admin to postgres` with `SET` or `ADMIN`. | Persistent privilege escalation for the migration role. Broad, security-sensitive, and not justified for one policy. Not recommended. |
| D. Apply migrations 1–7 only and defer 8 | Leave the bucket and policy unapplied. | The migration set is incomplete and the bucket is missing. Not recommended. |

**Recommendation: option A**, pending explicit user approval and an ADR. It is the least-privilege choice for the v1 design, where the frontend never accesses Storage directly. It also avoids a privilege grant that would outlive the policy.

## 10. What would change the verdict

- An ADR approving option A, followed by the migration 8 edit and a local re-run.
- Or an owner-run policy creation that is recorded, with the migration file split so the `postgres` path does not attempt `CREATE POLICY`.
- Then a re-run of the C5 check under the actual execution role, and R3 Stage 2 with two real users through the Storage API.

Until then, migration 8 must not be applied and Stage 2 must not start.
