# Milestone 1 — migration apply, rerun, and rollback evidence (audit item R2)

**Date:** 2026-12-01
**Database:** disposable `pgvector/pgvector:pg17` container — PostgreSQL 17.12, pgvector 0.8.7
**Environment:** Docker Desktop / WSL2 on Windows; repository bind-mounted read-only
**Live Supabase:** not contacted; no project credential used
**Result:** clean apply, rerun matrix, and both failure-injection cases **PASS**
**Inputs:** SHA-256 of every migration, test file, and suite is recorded in [`logs/00-environment.log`](logs/00-environment.log)

This directory closes audit item R2: it proves that each migration file applies atomically, records what actually happens when each file is re-run, and proves that a mid-file failure rolls the whole file back while leaving earlier migrations intact. It does **not** approve Gate G1 and does not apply anything to the project.

## Contents

| Path | Purpose |
| --- | --- |
| `scripts/run_evidence.sh` | Harness, executed inside the container. Five phases; exits non-zero on any failed check. |
| `scripts/run_windows.ps1` | Host wrapper: creates the container, mounts repo and logs, runs the harness, removes the container. |
| `sql/00_stubs.sql` | Local-only stand-ins for Supabase objects (`auth.uid()`, `storage.*`, client roles). Never applied to Supabase. |
| `sql/20_behaviour.sql` | Behavioral suite: 61 assertions. |
| `sql/30_structure.sql` | Structural suite: 35 assertions. |
| `sql/40_plan.sql` | Plan/storage assertions: 2. |
| `logs/00-environment.log` | UTC time, versions, input hashes. |
| `logs/01-clean-apply.log` | Per-file apply, each in its own transaction. |
| `logs/02-suites.log` | Full suite output and per-suite counts. |
| `logs/03-rerun-probe.log` | Per-file rerun exit codes, first error, before/after object snapshots. |
| `logs/04-failure-injection.log` | Injected failures and post-abort state queries. |
| `logs/05-summary.log` | Machine-readable summary; last line `overall=PASS`. |

The rerun probe and both failure cases are run in separate databases (`m1_rerun`, `m1_fail_tables`, `m1_fail_grants`); all are dropped and recreated inside the disposable container.

## How to run

Prerequisites: Docker Desktop with the `pgvector/pgvector:pg17` image (pulled on first run), PowerShell on the host. No network access is needed after the image is present, and no Supabase or Gemini credential is read.

```powershell
powershell -ExecutionPolicy Bypass -File docs\test-evidence\m1-migration-apply\scripts\run_windows.ps1
```

- Exit code `0` means every check passed; non-zero means a check failed and `05-summary.log` names it.
- `-Keep` leaves the container `rag-m1-r2` running for inspection. Without it, the wrapper removes the container and its anonymous volume in a `finally` block, including after a failed run.
- The wrapper only targets a container named `rag-m1-r2`. It refuses to remove an existing container of that name if its image is not `pgvector/pgvector*`.

To run the harness directly inside any container that already mounts the repository at `/repo`:

```bash
sed -i 's/\r$//' /repo/docs/test-evidence/m1-migration-apply/scripts/run_evidence.sh
bash /repo/docs/test-evidence/m1-migration-apply/scripts/run_evidence.sh
```

## What the harness does

1. **Clean apply.** Creates `m1_clean`, applies `sql/00_stubs.sql` and then the eight files from `supabase/migrations/` in lexicographic order. Every file is executed as `psql --single-transaction -v ON_ERROR_STOP=1`. The first non-zero exit aborts the run and marks it FAIL; otherwise the log ends with `### APPLY_COMPLETE`.
2. **Regression suites.** Runs the three suite files plus `supabase/tests/r1_auth_uid_privilege.sql` against `m1_clean`. Counts `ok:` notices, `FAIL:` lines, and `ERROR:` lines. The run fails unless the total is exactly 100.
3. **Rerun probe.** Builds `m1_rerun` from scratch (not from a clone of `m1_clean`, whose object counts are contaminated by the four permanent `test_*` helper functions the behavior suite creates), then re-applies each migration file once, in its own transaction, with a snapshot of public tables, indexes, non-extension functions, policies, non-internal triggers, app-role table grants, and default ACLs before and after.
4. **Failure injection.** Case A appends `select 1 / 0;` to a copy of the DDL-heavy tables migration and applies it after migration 1. Case B appends the same to a copy of the grants migration and applies it after migrations 1–5. Repository migration files are never modified; the injected copies live under `/tmp`.
5. **Summary.** Writes the counts and `overall=PASS|FAIL`, and exits with that status.

## Results

### Clean apply and assertions

Every file exited `0`; order was stubs, then migrations 1–8. Snapshot after apply: 4 tables, 17 indexes, 6 application functions, 16 policies, 6 triggers, 14 app-role table grants, 0 default ACLs.

| Suite | Exit | `ok:` | `FAIL:` | `ERROR:` |
| --- | --- | --- | --- | --- |
| `20_behaviour` | 0 | 61 | 0 | 0 |
| `30_structure` | 0 | 35 | 0 | 0 |
| `40_plan` | 0 | 2 | 0 | 0 |
| `r1_privilege` | 0 | 2 | 0 | 0 |
| **Total** | — | **100** | **0** | **0** |

Assertion split: 61 behavioral + 35 structural + 2 plan + 2 R1. The 100 count is executed `ok:` notices, not a raw grep of the files; the behavioral file also contains helper definition lines that a naive grep counts.

### Rerun matrix (measured, not assumed)

Each row is one re-application of that single file to the fully migrated `m1_rerun` database.

| Migration | Rerun exit | Snapshot unchanged | First error (SQLSTATE) |
| --- | --- | --- | --- |
| `20261128120000_extensions_and_roles.sql` | 0 | yes | — |
| `20261128120100_tables.sql` | 3 | yes | `42P07: relation "documents" already exists` |
| `20261128120200_functions_triggers.sql` | 3 | yes | `42723: function "set_updated_at" already exists with same argument types` |
| `20261128120300_indexes.sql` | 3 | yes | `42P07: relation "documents_user_created_idx" already exists` |
| `20261128120400_rls_policies.sql` | 3 | yes | `42710: policy "documents_owner_select" for table "documents" already exists` |
| `20261128120500_grants.sql` | 0 | yes | — |
| `20261128120600_match_document_chunks.sql` | 3 | yes | `42723: function "app_current_user_id" already exists with same argument types` |
| `20261128120700_storage.sql` | 3 | yes | `42710: policy "documents_storage_owner_select" for table "objects" already exists` |

Snapshot before and after is identical in all eight rows: `4|17|6|16|6|14|0`.

**Conclusion:** the migration set is **not rerunnable as a unit**. Two files are naturally idempotent (extension/role guards; grant/revoke statements). Six are not: they create named objects without existence guards, fail, and roll back atomically, leaving the database unchanged but not converging. This is the expected behavior of one-shot DDL migrations; it is documented rather than masked with unconditional `drop ... if exists`, which would make a rerun destructive. The harness encodes this expectation per file, so a new migration with the wrong behavior fails the run.

### Failure injection

| Case | Setup | Injected failure | Exit | State after abort |
| --- | --- | --- | --- | --- |
| A — DDL | Stubs + migration 1 | `division by zero` after migration 2's last statement | 3 | **0** public tables; roles 2; `vector` 1; `app_user` `USAGE` on `public` = true — migration 1 fully intact, migration 2 fully rolled back |
| B — grants | Stubs + migrations 1–5 | `division by zero` at the end of migration 6 | 3 | **0** app-role table grants; **0** default ACLs; 4 tables and 16 policies from migrations 1–5 intact |

In both cases the executed statements preceding the injected error are visible in `04-failure-injection.log` (e.g. `CREATE TABLE`, `CREATE INDEX`, `CREATE POLICY`, `GRANT`), followed by `ERROR: 22012: division by zero` and the `### failure_* rc=3` marker. The post-state queries prove the rollback covered the entire file, not just the failing statement.

## Supported recovery procedure

Given the measured behavior above:

1. **Fresh database (supported).** Apply the stubs (local harness only) and then all eight migrations once, in filename order, one transaction per file. This is the path that is proven here and the only path this evidence supports for a from-scratch environment.
2. **A file fails during first apply.** `--single-transaction` rolls back only that file; earlier files stay applied. Fix the cause, then either re-run just the failed file, or drop and recreate the database and re-apply the whole set. Never assume a partially applied file: the transaction boundary is what makes the state predictable.
3. **Do not re-run the set as a unit.** Only `20261128120000_extensions_and_roles.sql` and `20261128120500_grants.sql` succeed on a second run. The other six raise `42P07`/`42723`/`42710` and roll back. This is safe but non-convergent; a deployment runner must not retry them casually.
4. **Live database.** Once a migration is applied to a shared environment, never edit it and never replay it. Change behavior with a new forward migration. The Supabase CLI tracks applied versions, so it will not re-run a recorded file; this harness invokes the SQL files directly and is not a substitute for that tracking.
5. **A runner without per-file transactions (e.g. a SQL editor pasting statements).** Partially applied state is possible. Inspect objects, or reset the database, before retrying. The per-file single transaction used here is the supported alternative.
6. **Reset.** Every database in this harness is disposable: `drop database ... with (force)` and recreate. There is no production data path in this directory.

## Limitations

- **Local substitute for the platform.** `sql/00_stubs.sql` creates a minimal `auth` schema with a measured-shape `auth.uid()`, `auth.users`, `storage.buckets`, `storage.objects`, `storage.foldername`, and the client roles. It mirrors the measured live ACLs, but it is not Supabase. Live behavior (Storage API, JWT claims, real `auth.uid()` ownership) is still unverified and remains R3 and Gate G1 work.
- **Version skew.** This run used pgvector 0.8.7; the live project has 0.8.2 available. The migrations use no 0.8.7-only feature, but the first live call remains the compatibility check.
- **PostgreSQL 17 only.** The project runs 17.12 (C1); 15 and 16 were not tested.
- **Not the Supabase migration runner.** The harness proves the SQL files and their atomicity, not the CLI's version table, ordering, or hash checks.
- **Rerun probe scope.** It measures the effect of re-running individual files against a completed schema. It does not attempt partial-schema reruns or out-of-order application.
- **Failure injection is synthetic.** Appending `select 1 / 0;` proves transaction rollback, not that every real-world failure mode (timeout, connection loss, lock) behaves identically. A connection loss during `COMMIT` is outside what a local `psql` run can prove.
- **No timing or load measurements.** Durations are not recorded; this evidence is about correctness.
- **The 100-assertion suites are frozen copies** in `sql/`, except `supabase/tests/r1_auth_uid_privilege.sql`, which is read from the repository. If the canonical suites change, this directory must be refreshed deliberately; the recorded hashes make drift detectable.

## Cleanup

The wrapper removes container `rag-m1-r2` and its anonymous volume after the run, including on failure. This run left no container behind; unrelated containers and volumes were not touched. `docker ps -a --filter "name=rag-m1-r2"` returns nothing after a normal run.
