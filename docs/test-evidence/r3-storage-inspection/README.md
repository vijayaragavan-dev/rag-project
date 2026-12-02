# R3 Stage 1 — live Storage metadata inspection

**Date:** 2026-12-01
**Target:** Supabase direct host, database `postgres`, PostgreSQL 17.12, TLS 1.3
**Mode:** read-only. Every pass ran with `default_transaction_read_only=on` and `transaction_read_only=on`; the main pass used an explicit `BEGIN READ ONLY`.
**Live changes:** none. No DDL, DML, `GRANT`, `REVOKE`, role switch, temporary privilege probe, or Storage API call was executed.
**Result:** Stage 1 is complete. **Migration 8 is not ready as authored**, and R3 Stage 2 is blocked.

This directory closes audit item **R3 Stage 1 only**: the live ownership, role, policy, and bucket/object state that determines whether migration 8 can run. It does **not** prove Storage API cross-user isolation, and it does **not** apply migration 8. Nothing in Supabase was modified.

## Verdict

| Question | Measured answer |
| --- | --- |
| Who owns `storage.objects` and `storage.buckets`? | `supabase_storage_admin` |
| Is the migration role (`postgres`) the owner or a member of the owner? | No. `is_owner=false`, `member_of_owner=false`; `member`/`usage`/`set` on `supabase_storage_admin` are all false. |
| Is `postgres` a superuser? | No. `rolsuper=false`; it has `BYPASSRLS=true` and `CREATEROLE=true`. |
| Can migration 8's `CREATE POLICY` run as `postgres`? | No. PostgreSQL 17 requires table ownership for `CREATE POLICY`; the expected failure is SQLSTATE `42501` (`must be owner of table objects`). This was not executed; it follows from the measured role graph. |
| Current bucket, object, and policy counts | `0` buckets, `0` objects, `0` policies (both `pg_policies` and `pg_policy`). |
| Is the thread `documents` bucket already present? | No. `documents_bucket_state` returned 0 rows. |
| Is the thread policy already present? | No. `documents_policy_state` returned 0 rows. |

**Consequence:** migration 8's policy cannot be created by the migration role, and because each migration file runs in one transaction, the preceding `insert into storage.buckets` would roll back with it. No bucket and no policy exist today. The old C5 claim that `create policy` succeeded is not reproducible and is superseded; see [`inspection-report.md`](inspection-report.md).

## Contents

| Path | What it records |
| --- | --- |
| [`evidence/00-run-metadata.txt`](evidence/00-run-metadata.txt) | Run timestamps, driver SHA-256, read-only mode, target booleans, safety flags. |
| [`evidence/01-connection-and-read-only.txt`](evidence/01-connection-and-read-only.txt) | Identity, session settings, TLS version and cipher. |
| [`evidence/02-storage-schema.txt`](evidence/02-storage-schema.txt) | Schema owners, the 10 `storage` relations, RLS state, columns, constraints, indexes, triggers, rules. |
| [`evidence/03-policies-buckets-objects.txt`](evidence/03-policies-buckets-objects.txt) | Policy count (0), bucket count (0), object count (0), and the `documents` bucket/policy checks. |
| [`evidence/04-roles-and-privileges.txt`](evidence/04-roles-and-privileges.txt) | Role attributes, memberships, ownership checks, schema/table privileges, default ACLs, app-role presence. |
| [`evidence/05-functions-and-path-semantics.txt`](evidence/05-functions-and-path-semantics.txt) | `auth.uid()` and `storage.foldername(text)` definitions, function privileges, path-segment behavior. |
| [`evidence/06-column-privileges.txt`](evidence/06-column-privileges.txt) | 406 column-privilege rows for `storage.objects` and `storage.buckets`. |
| [`evidence/07-query-index.txt`](evidence/07-query-index.txt) | Every executed statement, its row count, and its error flag. |

## How the run was made

Five read-only passes were used: `raw` (main), `extra`, `extra2`, `extra3`, and `extra4`. Together they issued **48 probe entries**:

| Pass | Entries | Entries with `error=True` |
| --- | --- | --- |
| `raw` | 27 | 0 |
| `extra` | 9 | 0 |
| `extra2` | 8 | 0 |
| `extra3` | 3 | 2 |
| `extra4` | 1 | 0 |
| **Total** | **48** | **2** |

The two `extra3` failures are confined to the probe SQL and are not used for any conclusion: one called `has_function_privilege` with a function signature that does not exist, and one trigger-state query failed for a reason that was not captured. The successful repeat of the function-privilege probe is `extra4`. The trigger state is also covered by the successful `extra2.storage_triggers` query. **The error text for the two failed probes was not written to the evidence**, and they are not relied on for any conclusion. This is a known evidence gap, stated again in the report.

The main driver read the DSN from `DATABASE_URL_DIRECT` in the process environment and never printed or wrote it. Its SHA-256 is recorded in `00-run-metadata.txt`:

```text
d1baf9736c50629241dd3facb8e393b5bc960ed272dc3a723d0b61d7f77595f7
```

The driver itself is **not** included in this package: it is audit tooling, not application code, and it depends on `psycopg`, which is not an approved backend dependency. Every statement it ran is reproduced in `07-query-index.txt`, so the probe set is reconstructible without the script.

**Target provenance.** The `target` block in `00-run-metadata.txt` was asserted by the evidence generator, not captured from the run. It was re-checked at report time with a URL-parsing-only script (no database connection): `host_kind=supabase_direct`, `ref_matches_documented_preflight=True`, `port_is_5432=True`, `sslmode_set=False`. The project reference is deliberately not recorded in this package.

## What this proves

- The live Storage tables are owned by `supabase_storage_admin`, not by `postgres`.
- `postgres` has no ownership or membership path to `supabase_storage_admin`, so it cannot create a policy on `storage.objects`.
- There are currently no buckets, no objects, and no Storage policies.
- The live `auth.uid()` definition reads the legacy `request.jwt.claim.sub` first, then falls back to `request.jwt.claims->>'sub'`.
- `storage.foldername(text)` drops the last path segment; its exact edge-case behavior is recorded.

## What this does not prove

- **Storage API behavior.** No Storage API call was made. Cross-user object isolation belongs to R3 Stage 2.
- **Object contents or names.** No object row was read; only counts were selected.
- **What `authenticated` actually sees.** The inspection ran as `postgres`, which has `BYPASSRLS=true`. Catalog reads do not model row visibility for `authenticated` or `anon`.
- **Migration 8 application.** Nothing was applied. The SQLSTATE is predicted, not observed.
- **Dashboard/JWT configuration.** C8 is a dashboard setting; it is not readable from SQL and is outside this package.
- **A reproducible harness.** The query index is complete, but the five driver scripts are not committed and no single command re-runs the set.

## Limitations

- **Two failed probes, no error text.** The `error=True` flags are recorded, but the messages were not. The affected conclusions do not depend on them.
- **Snapshot in time.** The counts and ownership state are valid only for the recorded run.
- **Read-only by construction, not by policy.** The session was read-only, but the inspection still used a role with `BYPASSRLS` and broad table privileges.
- **Project reference withheld.** The target was verified by boolean comparison; the reference itself is not in the evidence.
- **No timing or load data.** This is a correctness inspection, not a performance test.

## Next step

A decision is required before migration 8 can be applied. The options and trade-offs are in [`inspection-report.md`](inspection-report.md). Do not apply migration 8 and do not start Stage 2 until that decision is recorded.
