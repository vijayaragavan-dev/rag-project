# Security Audit Remediation Tracker — Milestone 1

**Created:** 2026-12-01
**Source:** Independent read-only audit by `qa-security-reviewer` (separate session) of the eight migrations, ADR 0002, `docs/progress.md`, the Milestone 1 execution plan, the architecture documents, and the local harness.
**Audit verdict:** NOT READY — FIXES REQUIRED.

> This tracker records remediation status only. It is **not** a Gate G1 approval, and no item here authorizes applying a migration to Supabase. Gate G1 still requires explicit user approval after the blocking items close and the live post-apply checks are recorded.

## Status summary

| ID | Finding | Severity | Status |
| --- | --- | --- | --- |
| R1 | Conditional `GRANT EXECUTE ON FUNCTION auth.uid()` on a platform-owned function | High | **Resolved locally** (2026-12-01) |
| R2 | No migration-apply, re-run, or failure-injection evidence; no per-file transaction | High | **Resolved locally** (2026-12-01) |
| R3 | Live Storage API semantics unverified; C5 covers policy-creation privilege only | Medium | **Architecture decision approved; implementation and live verification pending** (ADR 0003, see below) |
| R4 | Citation `chunk_id` existence and `(document_id, user_id)` consistency not checked | Medium | Open |
| R5 | `auth.users` deletion cascades rows but orphans Storage objects | Medium | Open |
| R6 | `hnsw.ef_search` never applied; HNSW post-filter recall at scale unmeasured | Low | Open |
| R7 | Claim custody and worker cross-tenant metadata not in a residual-risk record | Medium | Open |
| R8 | Owner row-delete undecided; direct Storage read posture now decided | Low | Open — direct-read posture decided by ADR 0003 (no client policy); owner row-delete remains |
| R9 | Ordinal migration references remain ambiguous in several documents | Info | Open (R1 edits removed the two wrong ones; broader cleanup pending) |
| R10 | Default privileges do not revoke `PUBLIC` `EXECUTE` on functions (PM-observed) | Low | Open |
| R11 | `public` schema `CREATE` for app roles unmeasured after apply (PM-observed) | Low | Open |

## R1 — resolved locally

**Finding.** `20261128120500_grants.sql` conditionally ran `GRANT EXECUTE ON FUNCTION auth.uid()` for `app_user` and `app_worker`, depending on a platform object whose ACL was never measured. A local PostgreSQL 17.12 probe reproduced three outcomes for a non-owner grantor: with `PUBLIC` EXECUTE present the branch never fires (dead code); with `PUBLIC` revoked and the grantor holding `EXECUTE` without grant option it emits `WARNING: no privileges were granted` and the migration continues with the policy path broken; with the grantor holding no `EXECUTE` it raises `42501` mid-file. The silent outcome is the most dangerous, and none of the three is a usable control.

**Change.** The block was replaced with a read-only assertion:

- Collects roles lacking `has_function_privilege(role, 'auth.uid()', 'EXECUTE')`.
- Raises SQLSTATE `42501`, message `auth.uid() is not executable by <roles>. As the function owner (on Supabase, a platform role such as supabase_admin), run: grant execute on function auth.uid() to <roles>;`, hint `The migration role does not own this function and must not retry until the owner grants EXECUTE.`
- Performs no `GRANT` and no `REVOKE` on `auth.uid()`.

**Files changed.**

- `supabase/migrations/20261128120500_grants.sql` — block and section comment replaced; no other statement changed.
- `supabase/tests/r1_auth_uid_privilege.sql` — new regression file (scenario A: privilege present; scenario B: revoked, expects the custom diagnostic, then `rollback`).
- `docs/progress.md` — status, O20 bullet, and new *Security audit remediation* section.
- `docs/adr/0002-identity-accessor-without-auth-schema-usage.md` — decision paragraph and consequences bullet.
- `docs/architecture/database-design.md` — §5.2 note on migration 6 contents.
- `docs/security-audit-remediation.md` — this tracker.

**Verification executed** (disposable `pgvector/pgvector:pg17` container, PostgreSQL 17.12, no live connection):

| Check | Result |
| --- | --- |
| Stubs + all eight migrations, `ON_ERROR_STOP=1` | All exit 0 |
| `20_behaviour` / `30_structure` / `40_plan` | 61 / 35 / 2 `ok:` notices, unchanged |
| `70_r1_privilege.sql` (repo copy: `supabase/tests/r1_auth_uid_privilege.sql`) | 2 `ok:` notices (R1-A, R1-B) |
| Total | **100 `ok:`, 0 `FAIL:`, 0 `ERROR:`**, four suites exit 0 |
| Failure path: migrations 1–5, revoke `EXECUTE` from `PUBLIC`/`app_user`/`app_worker`, migration 6 with `-1` | Exit 3; `ERROR: auth.uid() is not executable by app_user, app_worker.` + hint |
| Forbidden strings in failure output | No `permission denied for function uid`; no grant attempt |
| State after rollback | 0 role table grants, 16 policies, 0 default ACLs |

Old-block behaviour was measured separately by running the exact removed block against an `auth.uid()` owned by another role, as a non-owner: all three outcomes reproduced, including `WARNING: no privileges were granted for "uid"` (silent no-op) and `ERROR: permission denied for function uid` (42501).

**Limits.** The assertion has not been observed on Supabase. The test file duplicates the assertion logic rather than executing the migration; the migration-level proof is the failure-path run above, which is recorded in `C:\Users\User\AppData\Local\Temp\opencode\m1-r1\fail_scenario.log` (outside the repository). The missing committed apply/assertion log artifact was tracked as R2 and is now closed above.

## R2 — resolved locally

**Finding.** The audit found no reproducible evidence that the eight files apply atomically, no measured statement about re-running them, and no failure-injection proof of rollback. The only apply evidence was a container run recorded outside the repository.

**Change.** A committed evidence harness now applies each file in its own transaction and records every outcome:

- `scripts/run_evidence.sh` — five phases inside a disposable `pgvector/pgvector:pg17` container: clean apply, regression suites, per-file rerun probe with object snapshots, two failure-injection cases, summary.
- `scripts/run_windows.ps1` — host wrapper; mounts the repository read-only at `/repo` and `logs/` writable at `/out`, runs the harness, and removes the container and its anonymous volume in a `finally` block.
- `sql/` — frozen local stubs and the three regression suites, so the evidence is reproducible from the repository alone. The fourth suite, `supabase/tests/r1_auth_uid_privilege.sql`, is read from its canonical location.
- `logs/` — full output of this run, with input SHA-256 hashes in `00-environment.log`.
- `README.md` — procedure, measured idempotence table, supported recovery procedure, and limitations.

**Verification executed** (PostgreSQL 17.12, pgvector 0.8.7, disposable container, no live connection):

| Check | Result |
| --- | --- |
| Stubs + eight migrations, **one transaction per file**, `ON_ERROR_STOP=1` | Every file exit 0; log ends `### APPLY_COMPLETE` |
| `20_behaviour` / `30_structure` / `40_plan` / `r1_privilege` | 61 / 35 / 2 / 2 `ok:`; 0 `FAIL:`; 0 `ERROR:`; all four exit 0 |
| Total assertions | **100 `ok:`** (baseline preserved) |
| Rerun of migration 1 (`extensions_and_roles`) | Exit 0; snapshot unchanged |
| Rerun of migration 6 (`grants`) | Exit 0; snapshot unchanged |
| Rerun of migrations 2, 3, 4, 5, 7, 8 | Exit 3 with `42P07` / `42723` / `42710`; snapshot unchanged in every case |
| Failure injection A: `division by zero` at end of tables migration, after migration 1 | Exit 3; 0 public tables, 2 roles, 1 extension, `public` `USAGE` still granted — file fully rolled back, earlier file intact |
| Failure injection B: `division by zero` at end of grants migration, after migrations 1–5 | Exit 3; 0 app-role table grants, 0 default ACLs, 4 tables and 16 policies intact |
| Summary | `overall=PASS`, harness exit 0 |

**Measured idempotence.** The set is **not rerunnable as a unit**. Only `20261128120000_extensions_and_roles.sql` and `20261128120500_grants.sql` converge on a second run. The other six create named objects without guards, fail with the SQLSTATE shown above, and roll back atomically. The harness asserts this per-file expectation, so a future migration that silently changes the behavior fails the run. Migration semantics were not altered to obtain a cosmetic rerun.

**Supported recovery.** On a fresh database, apply once in filename order, one transaction per file. If a file fails, only that file rolls back; fix forward, or reset and re-apply the set. Never replay the non-idempotent six; on a live database, use a new forward migration and let the Supabase CLI's version tracking prevent re-application. The full procedure is in `docs/test-evidence/m1-migration-apply/README.md`.

**Limits.** The run uses local stubs for `auth`, `storage`, and the client roles; it is not a Supabase environment, so R3 and the live post-apply checks remain. pgvector was 0.8.7 locally versus 0.8.2 on the project; the migrations use no 0.8.7-only feature, but the first live call is still the compatibility check. The harness does not exercise the Supabase CLI or its migration table, and a connection loss during `COMMIT` is outside what a local `psql` run can prove. Nothing was applied to Supabase.

## Remaining items

### R3 — Live storage semantics (Medium)

Stage 1 read-only inspection completed 2026-12-01; sanitized evidence is in `docs/test-evidence/r3-storage-inspection/`. Measured: `storage.objects` and `storage.buckets` are owned by `supabase_storage_admin`; `postgres` has table privileges but is not the owner and has no membership path to the owner. PostgreSQL 17 requires table ownership for `CREATE POLICY`, so migration 8's `documents_storage_owner_select` cannot be created as authored; the preceding bucket insert would roll back in a per-file transaction. The earlier C5 probe is not reproducible and is superseded; options and trade-offs are in `docs/test-evidence/r3-storage-inspection/inspection-report.md`. The policy-creation path is **decided**: Option A is approved by the user on 2026-12-01 (ADR 0003). The bucket stays private; the direct-client SELECT policy is removed from migration 8 as a separate authorized change; all access is backend-authorized with 60-second signed URLs. No migration has been edited or applied. **Status: architecture decision approved; implementation and live verification pending.** Stage 2 (Storage API cross-user isolation) remains blocked until the migration revision is authorized, applied, and verified. Owner: `database-specialist`, decision recorded by the project manager in ADR 0003.

### R4 — Citation target integrity (Medium)

Validate `chunk_id` existence and `(document_id, user_id)` consistency in the database, in addition to generation-time validation. Owner: `rag-specialist` with `database-specialist`. Verification: forged and cross-user chunk IDs rejected with `23514`; valid citation accepted.

### R5 — Account-deletion storage cleanup (Medium)

Define and test the deletion saga or sweep for orphaned bucket objects; record the residual window. Owner: `database-specialist` with `backend-specialist`.

### R6 — Retrieval tuning evidence (Low)

Set `hnsw.ef_search` in the request transaction (not inside the `stable` function), record `EXPLAIN (ANALYZE, BUFFERS)` at realistic cardinality, and verify iterative-scan availability on the project's pgvector 0.8.2. Owner: `database-specialist` with `backend-specialist`.

### R7 — Accepted-risk records (Medium)

Record claim custody (`app_user` can set its own claims) and worker cross-tenant metadata visibility as accepted risks with compensating controls and monitoring. Owner: `rag-architect` / project manager.

### R8 — Policy decisions (Low)

Decide whether owner row-delete before Storage cleanup and direct authenticated Storage reads are permitted. Remove the policy/grant if not, or document ordering and audit consequences. Owner: `rag-architect` with `database-specialist`.

### R9 — Documentation references (Info)

Replace remaining ordinal migration references with filenames. R1 removed the two incorrect "Migration 5" references; other ordinals remain. Owner: `database-specialist`.

### R10 — Default function privileges (Low, PM-observed)

`alter default privileges ... revoke all on functions from anon, authenticated` does not remove PostgreSQL's default `PUBLIC` `EXECUTE`. Add `revoke all on functions from public` and grant explicitly; verify trigger functions still fire. Owner: `database-specialist`.

### R11 — `public` schema CREATE (Low, PM-observed)

After apply, check `has_schema_privilege('app_user', 'public', 'create')` and revoke `PUBLIC` `CREATE` if present, then record the result. Owner: `database-specialist`.

## Gate G1

Not requested and not passed. Blocking before a gate review: R1 (closed locally), R2 (closed locally), R3. The live post-apply checks listed in `docs/milestone-1-database-foundation-plan.md` still have to run and be recorded.
