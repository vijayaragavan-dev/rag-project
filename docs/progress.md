# Progress

**Updated:** 2026-12-01
**Current milestone:** Milestone 1 — Database Foundation
**Status:** The eight migrations are authored. The C4 blocking defect is **corrected in the migration set and verified locally**: the retrieval path now uses `public.app_current_user_id()` instead of `auth.uid()`, and migration 1 no longer attempts an impossible grant on schema `auth`. The rotated direct credential was verified against the live project on 2026-12-01 (PostgreSQL 17.12, TLS 1.3). **Nothing has been applied to Supabase:** no table, role, bucket, policy, or extension exists there. The independent security audit was completed on 2026-12-01 with the verdict **NOT READY — FIXES REQUIRED**; audit items R1 and R2 are resolved locally, R3's architecture is decided by ADR 0003 but implementation and live verification are pending, and R4–R11 remain open (see *Security audit remediation*). Gate G1 has not been requested or passed. The separate **Task 1 — Backend Foundation** was explicitly authorized and implemented locally on 2026-12-01; see *Backend foundation (Task 1)*. It does not connect to Supabase. The separate **Task 2 — PostgreSQL Database Integration Foundation** was authorized and implemented locally on 2026-12-01; see *Database integration foundation (Task 2)*. It adds a connection pool and `/ready`, connects to no live Supabase, and applies no migration.

## Completed

- Nine architecture documents finalized and cross-checked (`docs/architecture/`). All remain **Proposed** as designs; the database baseline now has local execution evidence.
- `AGENTS.md` aligned with the finalized design:
  - §2 states the active milestone and the no-code gate.
  - §3.1 records the approved dependency set with purpose and justification.
  - §8 holds the full backend and frontend settings union.
- Supabase API key naming unified on `SUPABASE_SECRET_KEY` / `SUPABASE_PUBLISHABLE_KEY` / `VITE_SUPABASE_PUBLISHABLE_KEY`; decision recorded in `docs/adr/0001-supabase-api-key-naming.md`.
- Embedding revision pinned and verified against the upstream model repository: `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`.
- Gemini default `gemini-3.8-flash` verified as a published stable endpoint.
- Milestone 1 execution plan written: `docs/milestone-1-database-foundation-plan.md`.
- Eight migration files authored in `supabase/migrations/`, in the `database-design.md` §11 order. No passwords, no seed data, no application code.
- Project-side checks C1–C8 executed on 2026-11-29: C1, C2, C3, C6, C7 **VERIFIED**; C4 **FAILED**; C5 **SUPERSEDED** by R3 Stage 1 on 2026-12-01 (policy creation blocked); C8 dashboard-only and now reported by the user.
- **O20 applied to the migration set on 2026-12-01:**
  - Migration 1 no longer grants `USAGE` on `auth`; the impossible guard is gone and the reason is recorded in the file.
  - Migration 7 creates `public.app_current_user_id()` (SQL, `STABLE`, `SECURITY INVOKER`, `search_path = public, pg_temp`) and uses it in `match_document_chunks`.
  - The helper's `EXECUTE` is revoked from `PUBLIC`, `anon`, and `authenticated`, and granted to `app_user` only.
  - `20261128120500_grants.sql` no longer attempts a `GRANT` on the platform-owned `auth.uid()`; audit item R1 replaced that block with a read-only privilege assertion (see *Security audit remediation*).
  - RLS policies are intentionally unchanged; they were measured to work without schema `USAGE`.
- Decision record written: `docs/adr/0002-identity-accessor-without-auth-schema-usage.md`.
- Local verification on PostgreSQL 17.12 with pgvector 0.8.7, in a disposable container, from an empty database:
  - **Behavioral:** 61 assertions, 61 passed, 0 failed.
  - **Structural:** 35 assertions, 35 passed, 0 failed.
  - **Plan/storage:** 2 assertions, 2 passed, 0 failed.
  - **Total:** 98 passed, 0 failed at the pre-R1 stage; the current total including `supabase/tests/r1_auth_uid_privilege.sql` is **100**, re-verified for R2.
  - The recorded pre-change baseline was 77 assertions (46 behavioral + 31 structural) plus 2 plan assertions. Executed `ok:` notices are the authoritative count; the behavioral file contains two helper definition lines that a raw `grep` also matches.
- Migration apply, rerun, and rollback evidence committed under `docs/test-evidence/m1-migration-apply/` (audit R2): per-file atomic apply, 100 assertions, a measured rerun matrix (2 idempotent, 6 atomic failures), and two failure-injection proofs with earlier migrations intact.

## Backend foundation (Task 1) — 2026-12-01

The user explicitly authorized Task 1 outside the Milestone 1 sequence. This is a recorded scope decision: the user instruction overrides the `AGENTS.md` §2 no-code gate for this task only. No database, authentication, upload, embedding, Gemini, or RAG code was added, and nothing in Supabase was touched.

Created `backend/` (FastAPI application shell):

- Validated Pydantic Settings for the 11 settings the shell actually reads; `backend/.env.example` is asserted against the settings model by a test.
- Structured JSON/console logging with request-ID context, sensitive-key redaction, and `uvicorn.access` disabled.
- Pure-ASGI request-ID middleware (contract header regex, UUIDv4 fallback) and security headers. CSP applies only to JSON responses so `/docs` and `/redoc` can load their assets; `Cache-Control: no-store` applies to the API prefix; HSTS only in production with `HSTS_ENABLED=true`.
- Standard error envelope with catalog codes for 404/405/422/500. Validation `details` is `{"fields":[...]}` per `api-contracts.md` §3.1 (object or null), and never echoes the rejected input.
- `GET /health` only at that point. `/ready` was intentionally absent until the database and embedding-model checks existed; no fake readiness was shipped. The database check was delivered by Task 2; the embedding check is still pending.
- 67 deterministic tests: no network, no model download, no real `.env` read.

Verification (from `backend/`):

- `uv run pytest -q` → `67 passed`, exit 0.
- `uv run ruff check .` → all checks passed, exit 0.
- `uv run ruff format --check .` → 19 files formatted, exit 0.
- `uv run mypy app` → no issues in 12 source files, exit 0.
- `uvicorn app.main:app --host 127.0.0.1 --port 8010 --no-server-header` smoke: `/health` 200 `{"status":"ok"}` with request ID and JSON CSP; `/docs` 200 HTML without CSP and with `nosniff`; `/api/v1/nope` 404 JSON envelope with CSP and `no-store`; no `Server` header; port released afterward.

Dependency note: `uv.lock` is tracked (not ignored) per `AGENTS.md` §12. FastAPI 0.165.0 declares `opentelemetry-api` as a transitive runtime dependency; no OpenTelemetry SDK, exporter, configuration, or instrumentation is installed or used.

Deferred by design at Task 1: authentication/JWT verification, upload/chat routes, services and repositories, rate limiting, and JSON body-limit middleware. The database client, `/ready`, and `api/deps.py` were delivered by Task 2. Each remaining item arrives with the milestone that gives it behavior.

Not verified: production deployment, real TLS/HSTS, browser execution of the docs page beyond its headers, and any live Supabase integration.

## Database integration foundation (Task 2) — 2026-12-01

The user explicitly authorized Task 2 outside the Milestone 1 sequence, after accepting Task 1. This is a recorded scope decision. No migration was edited or applied, no Supabase connection was made, and no authentication, Storage, upload, ingestion, embedding, Gemini, RAG, or frontend code was added.

Implemented in `backend/`:

- SQLAlchemy 2.x async engine over `asyncpg`, **Core only** — no ORM models, no declarative base, and no SQL beyond the readiness `SELECT 1`. The stack is the one approved in `AGENTS.md` §3.1; the settings mirror `database-design.md` §5.6.
- Nine new settings: `DATABASE_URL` (`SecretStr`; empty means unconfigured), pool size, overflow, acquisition timeout, recycle, statement-cache size, command timeout, asyncpg connect timeout, and readiness deadline. The DSN must use `postgresql+asyncpg`, include username/password/host/database, and parse a valid host and port. Validation errors name the variable and never echo the value; `hide_input_in_errors=true` covers pydantic's own rendering.
- One engine per process, built in the lifespan and disposed in a `finally`; connections are lazy, so a database outage does not stop `/health`. Staging and production without `DATABASE_URL` fail startup.
- Pool: `pool_pre_ping`, recycle, bounded size, `hide_parameters=true`, asyncpg connect/command timeouts, and statement caches disabled by default for the transaction pooler.
- `app/api/deps.py`: `get_database` (503 `database_unavailable` when absent, unconfigured, or already disposed) and `get_connection`, whose transaction commits on success and rolls back on exception. Driver and pool failures on the request path are mapped to the same 503 envelope and logged sanitized, so they cannot become a 500 with a traceback. No route consumes the dependencies yet; write routes must declare `Depends(get_connection, scope="function")` because FastAPI runs request-scoped exits after the response is sent.
- `GET /ready`: 200 `{"status":"ready","checks":{"database":"ok"}}`, or 503 `not_ready` with `details.checks.database` = `not_configured`/`unavailable`, `Cache-Control: no-store`, and no DSN, host, SQL, or exception text. An unexpected probe exception fails closed instead of returning 500. The embedding-model check is not implemented and is documented as such in `api-contracts.md` §7.2.
- `sanitize_database_error` removes the whole database URL (not only its credentials), `password=`/`pwd=`, bearer tokens, and JWTs from logged text; an engine-factory failure is re-raised without chaining the driver message.

Verification (from `backend/`):

- `uv run pytest -q` → **182 passed, 3 skipped**, exit 0. The Task 1 suite (67 tests at acceptance) remains present and passing; the 3 skipped are the opt-in live tests.
- Live integration against a disposable PostgreSQL **17.12** container via `TEST_DATABASE_URL`: **3 passed**, exit 0 — real `ping()`, a pooled connection, a committed transaction, the pool reporting zero checked-out connections afterwards, and an unreachable port returning `False`.
- `uv sync` → exit 0; `uv run python -c "import app.main"` → exit 0.
- `uv run ruff check .` → exit 0; `uv run ruff format --check .` → 32 files, exit 0; `uv run mypy app` → no issues in 17 source files, exit 0.
- Startup smoke with a live uvicorn process: `/health` 200 and `/ready` 200 with the container reachable; `/health` 200 and `/ready` 503 `not_configured` without `DATABASE_URL`; `/health` 200 and `/ready` 503 `unavailable` (2-second deadline) with the port closed. No log contained the DSN, host, port, database name, or password in any scenario; the unconfigured run logged `database_not_configured` once.

Not implemented, deliberately:

- The startup `current_user` / `rolbypassrls` / RLS assertions in `database-design.md` §5.6 require the applied schema and remain owned by the migration milestone. A green `/ready` proves connectivity, not RLS.
- `DATABASE_WORKER_URL` and the worker pool settings are not read: there is no worker process.
- No repositories, data-access routes, authentication, or Storage.

Not verified: any Supabase connection (direct or pooler), TLS, IPv6 direct-host behavior, real pooler statement-cache behavior, and the RLS assertions above. The local container is not evidence for the deployed environment.

### Independent review and remediation — 2026-12-01

A second `qa-security-reviewer` session reviewed the Task 2 code read-only and returned **approve with conditions**: no Critical or High finding, no confirmed secret-leak path, fail-closed readiness, pool arguments matching §5.6, and no scope violation. The reviewer could not execute commands (its profile denied `shell`), so the command evidence above is the project manager's; the review itself is static.

Remediated before acceptance:

- **M1 — request-path database failures became 500.** `get_connection` now maps `SQLAlchemyError` and an absent/disposed client to 503 `database_unavailable`, logging `error_type` plus sanitized text and never `exc_info`. Tests cover the 503, the catalog message, the absence of a chained driver traceback, and the log contents.
- **M2 — commit ordering for future writes.** FastAPI 0.165 runs request-scoped yield exits after the response is sent. The dependency docstring and README now require `Depends(get_connection, scope="function")` (or an explicit commit) for write routes.
- **M3 — transaction mode was unproven.** Added a fake-engine test proving `transaction()` calls `begin()` and not `connect()`; verified by mutation (switching to `connect()` fails the test).
- **L1** the `database_unavailable` message is now the catalog string verbatim; **L2** the sanitizer removes the whole database URL, not only its credentials; **L3** `is_configured` is derived from the engine, so a disposed client yields 503 instead of 500; **L4** the readiness-timeout assertion was tightened so a 4-second regression fails; **L5** readiness fails closed on an unexpected probe exception, with tests for a raising probe, a non-client state, and disposal.

Not actioned, recorded: the OpenAPI 503 response has an example but no JSON schema (a shared error-envelope model is outside Task 2); a WARNING per failed probe during a sustained outage; and the pool-internals assertions remain brittle across SQLAlchemy upgrades, though a behavioural test covers the same mapping.

## Storage access decision (ADR 0003) — 2026-12-01

The user approved **Option A** for the migration 8 blocker on 2026-12-01: keep the `documents` bucket private, remove the incompatible direct-client `SELECT` policy from migration 8, and authorize all document access in the FastAPI backend with short-lived signed URLs. The decision is recorded in `docs/adr/0003-private-storage-backend-controlled-access.md`; the ordered, separately authorized implementation steps are in `docs/implementation-plans/storage-backend-controlled-access.md`.

This was a **documentation and planning authorization only**. No migration was edited or applied, no role/grant/policy/bucket was changed, no Storage API was called, and no backend endpoint exists. R3 is **not** resolved: status **"Architecture decision approved; implementation and live verification pending."** Gate G1 remains blocked.

Documentation reconciled with the decision: `database-design.md` §10/§11, `security-design.md` §4/§6/§15, `architecture-decisions.md` D9/H4, `authentication-and-authorization.md` §6/§7, `api-contracts.md` §4.6, `system-overview.md` §10, the milestone plan's storage step and pre-measurement notes, and `docs/security-audit-remediation.md` R3/R8.

## Security audit remediation

An independent read-only review (`qa-security-reviewer`, separate session) audited the eight migrations, ADR 0002, the execution plan, the local harness, and the recorded logs on 2026-12-01. Its verdict was **NOT READY — FIXES REQUIRED**. Findings are tracked in `docs/security-audit-remediation.md`; that tracker is not a Gate G1 approval.

| Item | Finding | Status |
| --- | --- | --- |
| R1 | Conditional `GRANT EXECUTE ON FUNCTION auth.uid()` on a platform-owned function | **Resolved locally** |
| R2 | No migration-apply, rerun, or failure-rollback evidence; no per-file transaction | **Resolved locally** |
| R3 | Live storage semantics and policy path | **Architecture decision approved (ADR 0003, 2026-12-01); implementation and live verification pending** |
| R4–R11 | Citation targets, storage lifecycle, `hnsw.ef_search`, accepted-risk records, policy decisions, doc references, default-privilege `PUBLIC` revoke, `public` CREATE check | Open |

R1 evidence — 2026-12-01, disposable PostgreSQL 17.12 + pgvector 0.8.7 container, no live connection:

- `20261128120500_grants.sql` contains **no** `GRANT` or `REVOKE` on `auth.uid()`. It asserts that `app_user` and `app_worker` hold `EXECUTE` and raises SQLSTATE `42501` with an owner-side remedy if they do not.
- Happy path: stubs plus all eight migrations applied with `ON_ERROR_STOP=1`. `20_behaviour` 61, `30_structure` 35, `40_plan` 2, and the new `supabase/tests/r1_auth_uid_privilege.sql` 2 `ok:` notices — **100 total, 0 `FAIL:`, 0 `ERROR:`**, all four suites exit 0.
- Failure path: migrations 1–5 applied, `EXECUTE` revoked from `PUBLIC`, `app_user`, and `app_worker`, then migration 6 applied with `ON_ERROR_STOP=1 -1`. Exit code 3; stderr begins `ERROR:  auth.uid() is not executable by app_user, app_worker.` and carries the `HINT`; no `permission denied for function uid` and no grant attempt. After rollback: 0 table grants, 16 policies, 0 default ACLs — no partial state.
- Not run: anything against Supabase. The assertion has not been observed on the project; the platform's `auth.uid()` ACL is still only what C4/C7 recorded.

R2 evidence — 2026-12-01, same disposable PostgreSQL 17.12 + pgvector 0.8.7 image, no live connection; committed in `docs/test-evidence/m1-migration-apply/`:

- Apply: stubs plus each of the eight migrations executed as `psql --single-transaction -v ON_ERROR_STOP=1`, in filename order. Every file exited 0; the clean-apply log ends `### APPLY_COMPLETE`.
- Assertions: 61 behavioral + 35 structural + 2 plan + 2 R1 = **100 `ok:`**, 0 `FAIL:`, 0 `ERROR:`; all four suites exit 0.
- Rerun: only `20261128120000_extensions_and_roles.sql` and `20261128120500_grants.sql` succeed on a second run. The other six fail with `42P07`/`42723`/`42710` and roll back; the object snapshot before and after is identical in all eight cases. The set is **not rerunnable as a unit**, and the harness asserts that per-file expectation.
- Failure injection A: `division by zero` appended to a copy of the tables migration, applied after migration 1. Exit 3; 0 public tables, 2 roles, `vector` installed, `public` `USAGE` retained — the whole file rolled back and migration 1 stayed intact.
- Failure injection B: `division by zero` appended to a copy of the grants migration, applied after migrations 1–5. Exit 3; 0 app-role table grants, 0 default ACLs, 4 tables and 16 policies from earlier migrations intact.
- Recovery procedure and limitations are in the evidence `README.md`. The stubs are local stand-ins, not Supabase; pgvector 0.8.7 locally versus 0.8.2 on the project remains a live compatibility check.

## Verified locally

| Area | Evidence |
| --- | --- |
| Migration order | All eight applied with `ON_ERROR_STOP=1` from an empty database. |
| Atomic apply | Each file applied in its own transaction; every file exit 0, ending `### APPLY_COMPLETE`. |
| Rerun behavior | 2 of 8 files idempotent; 6 fail atomically with unchanged object snapshots; documented, not masked. |
| Failure rollback | Injected `division by zero` left 0 tables (case A) and 0 grants / 0 default ACLs (case B), with earlier migrations intact. |
| Roles | `rolsuper=f`, `rolbypassrls=f`, `rolinherit=f`, `rolcanlogin=t` for `app_user` and `app_worker`. |
| RLS | `relrowsecurity=t` and `relforcerowsecurity=t` on all four tables; no policy uses `true`. |
| Cross-user isolation | 0 rows on select/update, and `42501` on insert, for a mismatched claim. |
| Column grants | Exact matrix captured; `storage_path`, `content_hash`, `filename`, `mime_type` are not updatable by either role. |
| State machine | `pending→processing→ready\|failed`, `failed→pending\|deleting`, `ready→deleting`; invalid transitions raise `23514`. |
| Fencing | Final commit with a stale `ingestion_attempts` updates 0 rows. |
| Citation validation | Valid assistant insert accepted; score >1, unknown key, 21 elements, and user-owned citations rejected with `23514`. |
| Citation immutability | Any field change rejected; snippet redaction allowed only while the owned document is `deleting`. |
| Retrieval | Owner scope, threshold and document filters, identity mismatch `42501`, null args `22004`, range `22023`; top-k honored; unready documents excluded. |
| Identity accessor | Legacy key, JSON fallback, legacy precedence, empty/missing claims → `NULL`, malformed UUID → `22P02`. |
| No `auth` dependency | `app_user` holds no `USAGE` on `auth`; accessor, RLS, retrieval, and a PL/pgSQL wrapper all execute successfully under that condition. |
| Accessor privileges | SQL, `STABLE`, `SECURITY INVOKER`, pinned `search_path`, owned by the migration role; `EXECUTE` only for `app_user`, not `PUBLIC`/`anon`/`authenticated`/`app_worker`. |
| Retrieval body | No `auth.uid()` reference; calls `public.app_current_user_id()`. |
| Extension schema | Retrieval works with pgvector in `extensions` and role `search_path = public, extensions, pg_temp`, when connecting as the role over TCP. |
| Storage | Local stubs only: private bucket row; SELECT-only policy for `authenticated`; no client write policy. Live policy creation is blocked — see R3 Stage 1. |
| Cascades | Document delete cascades chunks; the citation snapshot survives. |

## Live connection — 2026-12-01

The rotated direct credential was read from the process environment and used with a read-only session. No value, password, host, or credential-derived string was printed, written to a file, or logged.

| Field | Result |
| --- | --- |
| Connection | **SUCCESS** |
| PostgreSQL | `17.12` (`server_version_num` 170012) |
| Database / user | `postgres` / `postgres` |
| Endpoint | Direct `db.<ref>.supabase.co:5432`, resolved address matches the connected server; not a pooler |
| SSL | `pg_stat_ssl.ssl = true`, TLSv1.3 |
| Session | `default_transaction_read_only = on`, not in recovery |
| Files / database objects modified | **NO** |

## Project compatibility checks — executed 2026-11-29

| # | Check | Status | Evidence |
| --- | --- | --- | --- |
| C1 | PostgreSQL version | **VERIFIED** | `17.12`, `server_version_num` 170012, `PostgreSQL 17.12 on aarch64-unknown-linux-gnu`. Same major as the local verification run. |
| C2 | pgvector availability, version, schema | **VERIFIED** (not installed yet; installability proven) | `installed_version` is empty; available at `0.8.2`. The `extensions` schema exists and is owned by `postgres`. Creating `vector` in `extensions` inside a rolled-back transaction succeeded and reported `0.8.2`. |
| C3 | Connection identity and TLS | **VERIFIED** | `postgres@postgres`, server `[2406:da1a:109c:2600:cd0d:caf8:77e6:3c02]:5432`, `ssl = true`, `search_path = "$user", public, extensions`. |
| C4 | Privileges on `auth` and `extensions` | **FAILED — remediated in the migration set; live re-check pending** | `auth` is owned by `supabase_admin`; `postgres` holds `USAGE` only (`postgres=U/supabase_admin`, no grant option). `grant usage on schema auth to <role>` returns `WARNING: no privileges were granted for "auth"`, leaves `nspacl` unchanged, and `has_schema_privilege` stays false. The same warning occurs when granting to `PUBLIC`. `extensions` is owned by `postgres` with `USAGE WITH GRANT OPTION`; grants there work. O20 removes the dependency; see ADR 0002. |
| C5 | `storage.objects` ownership | **SUPERSEDED — NOT REPRODUCIBLE** | R3 Stage 1 (2026-12-01) measured that `postgres` is not the owner of `storage.objects`, is not a member of `supabase_storage_admin`, and has no membership path to it; PostgreSQL 17 requires table ownership for `CREATE POLICY`. The original probe did not record its execution role. Treat policy creation as unverified; see `docs/test-evidence/r3-storage-inspection/`. |
| C6 | Role-creation capability | **VERIFIED** | `postgres`: `rolsuper=f`, `rolcreaterole=t`, `rolbypassrls=t`, `is_superuser=off`. `create role` with the migration's attribute list succeeded in a rolled-back transaction. `app_user` and `app_worker` do not exist yet. |
| C7 | `auth.uid()` claims key | **VERIFIED** | The definition coalesces `current_setting('request.jwt.claim.sub')` first, then `request.jwt.claims->>'sub'`. The backend's `request.jwt.claims` JSON is read correctly; the legacy key is also honoured. |
| C8 | JWT signing configuration | **REPORTED** (user-supplied dashboard evidence; not independently reproduced) | Current signing key is ECC P-256, corresponding to ES256. A previous HS256 key remains for verification of unexpired legacy tokens. Backend defaults stay `SUPABASE_JWT_ALGORITHMS=ES256,RS256` with JWKS mode; `ALLOW_LEGACY_HS256` stays false unless a legacy-token path is deliberately enabled. |

### Probe results (all rolled back)

| Probe | Result |
| --- | --- |
| A — temporary role, `USAGE` on `auth` and on the extension schema | Role created. `auth` grant: warning, no effect. Extension-schema grant: applied (control). |
| B — `create policy` on `storage.objects` for `authenticated` | **Contradicted by R3 Stage 1 (2026-12-01).** The probe reported success but did not record its execution role; the current role graph makes success as `postgres` impossible. Not reproducible. |
| C — the three `alter default privileges` statements from migration 6 | All three succeeded. |
| D — do those default-privilege revokes take effect | A table created afterwards had `anon_select=false`, `authenticated_select=false`; `relacl` was `postgres=arwdDxtm/postgres \| service_role=Dxtm/postgres`. |
| E — migration 1's privileged statements | `create extension vector with schema extensions` → `0.8.2` in `extensions`; both roles created; `public` and `extensions` grants applied; `alter role ... set search_path` applied. The `auth` grant did **not** apply. |
| F — `insert into storage.buckets ('documents', ...)` from migration 8 | Succeeded; the row was visible inside the transaction only. |
| Residue after all probes | `pg_roles` probe/app roles 0, `vector` extension 0, `documents` bucket 0, probe policies 0, probe relations 0, `public` relations 0 (baseline 0). **CLEAN.** |

### Other measured facts

- `max_connections = 60`; 13 connections active at check time. The Free plan budget is tighter than the design assumed; pool sizes stay at their defaults until a load measurement exists.
- `public` schema contains no relations; no name collisions for the four tables.
- `storage.objects` has no policies; `storage.buckets` has no rows.
- Default ACL for `postgres` in `public`: new tables grant `anon`, `authenticated`, and `service_role` `Dxtm` (TRUNCATE, REFERENCES, TRIGGER, MAINTAIN). Migration 6's revokes remove the first two; `service_role` keeps `Dxtm`, which the design does not revoke.
- Installed extensions: `plpgsql`, `pg_stat_statements`, `pgcrypto`, `supabase_vault`, `uuid-ossp`. `vector` is **not** installed; migration 1 will create it in `extensions`.

## C4 failure and O20 resolution

`GRANT USAGE ON SCHEMA auth TO app_user` does not raise. It emits `WARNING: no privileges were granted for "auth"` and changes nothing. Migration 1's `exception when insufficient_privilege` therefore never fired, so migration 1 would have reported success with the privilege still missing.

Measured impact:

- `match_document_chunks` called `auth.uid()` in a PL/pgSQL body. That body is compiled on first execution as the calling role; without `USAGE` on `auth` it raises `42501 permission denied for schema auth`. Reproduced with a function of the same shape.
- A SQL-language body fails the same way during startup.
- RLS policies are unaffected: they are parsed when created and evaluated by OID. A role without `USAGE` on `auth` selected 0 rows with no error.
- Triggers, indexes, and the storage policy reference no `auth` object, so the blast radius was exactly one function.

The applied remedy (ADR 0002):

```sql
create function public.app_current_user_id()
returns uuid
language sql
stable
security invoker
set search_path = public, pg_temp
as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim.sub', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb) ->> 'sub'
  )::uuid
$$;
```

`match_document_chunks` now calls it, and migration 1 no longer attempts the `auth` grant. The helper is executable by `app_user` only; `PUBLIC`, `anon`, `authenticated`, and `app_worker` are revoked. It is `SECURITY INVOKER`, so it reads the caller's claims and cannot become an impersonation primitive.

## Credential handling

- An earlier direct connection string was pasted into chat. The user explicitly authorised its use for the checks; `AGENTS.md` §8 normally requires rotation first, and that override was recorded here. The password has since been rotated.
- The rotated value was used only from the process environment for the 2026-12-01 read-only connection. It was not written to a file, not committed, and not printed; output passed through a redaction filter. The connection succeeded.
- **Recommended:** keep the rotated password in the environment or a secret manager, never in chat or a file. Rotate again before production if the current value is ever exposed.
- Files created outside the repository: `C:\Users\User\AppData\Local\Temp\opencode\m1\` (probe scripts, SQL harness, one disposable Python virtual environment). None contains a credential. The disposable database container is removed after verification.

## Access audit (this environment)

| Item | Result |
| --- | --- |
| `.env` / `.env.*` in the repository | None present. No real `.env` was read. |
| `DATABASE_URL_DIRECT` in the shell | Present at process scope only (injected by the session), absent at User and Machine scope. Used read-only; never printed. |
| Supabase CLI / linked project | Not installed. No `~/.supabase`, no `supabase/config.toml`. |
| `psql` on the host | Not installed. A disposable `psycopg 3.3.9` environment and a disposable `pgvector/pgvector:pg17` container were used instead. |
| Direct host reachability | IPv6 only (no A record); TCP 5432 reachable; TLS 1.3 negotiated. |
| No silent method switch | None. The direct host was the only endpoint used; the pooler was never contacted. |
| Secrets read, printed, or invented | None. |

## Not verified

- **Live application of the migrations:** not done. No Gate G1 approval has been requested.
- **Live re-check of C4 after the correction:** not done, because it requires applying the migrations.
- **C8:** the ES256/legacy-HS256 configuration is user-reported; no agent read the dashboard.
- **Independent QA/security review:** completed 2026-12-01 by `qa-security-reviewer` in a separate read-only session. Verdict: **NOT READY — FIXES REQUIRED**; items R1 and R2 are resolved locally, R3's architecture is decided by ADR 0003 (implementation pending), and R4–R11 remain open. The reviewer did not execute the suites; the assertion counts are recorded artifacts, re-counted by the project manager.
- **pgvector 0.8.2 compatibility:** the local run used 0.8.7. The retrieval SQL uses no 0.8.7-only feature, but the first live call is the compatibility check.
- **PostgreSQL 15 and 16 compatibility:** not tested. The project runs 17.12, the same major as the local run.
- **The `service_role` default `Dxtm` grant on new tables in `public`:** measured, not yet decided.
- **Supabase connectivity:** none. The Task 2 database layer was exercised only against a disposable local PostgreSQL 17.12 container over `127.0.0.1`; the Supabase pooler, TLS, and the IPv6 direct host are unverified.
- **Database startup assertions:** `current_user`, `rolbypassrls`, and forced/active RLS are not checked by the application; they need the applied schema.

## Required to proceed

| Input | Secret? | How to provide |
| --- | --- | --- |
| Authorization to revise migration 8 (ADR 0003), then to apply the eight migrations (Gate G1) | No | Explicit approval of the migration diff first; G1 only after reviewing this record, ADR 0002, and ADR 0003. |
| Live post-apply verification window | No | Run C4, C2, G1–G9 on the project immediately after apply; record output here. |
| Audit remediation | No | Close the audit items: R3 requires the migration revision, apply, and Stage 2 evidence; R4–R11 remain open. Record in `docs/security-audit-remediation.md`. |

## Open decisions

| ID | State |
| --- | --- |
| O1 `GEMINI_MODEL` | Narrowed: model verified as published; key-level access unverified. |
| O2 JWKS vs HS256 | **Narrowed:** current key is ES256; legacy HS256 retained for unexpired tokens. JWKS remains the default verification mode. |
| O3 pgvector version | **Closed for the project:** 0.8.2 available, not installed; migration 1 installs it into `extensions`. |
| O4 HNSW tuning | Open until query plans exist on realistic data. |
| O5 embedding revision | Closed. |
| O20 identity accessor | **Closed for the migration set:** `public.app_current_user_id()` replaced `auth.uid()` on the retrieval path; ADR 0002. Live verification follows apply. |
| O6–O19 | Unchanged; see `docs/architecture/architecture-decisions.md` §7. |

## Risks

- The corrected migrations have not run on the project. The first live call of `match_document_chunks` remains the real integration check.
- `max_connections = 60` with 13 already in use. Pool sizes stay at defaults; measure before raising them.
- The direct host is IPv6-only from this network. Any deployment target without IPv6 must use the pooler, which is a separate connection decision.
- `app_worker` can see `pending`/`processing`/`deleting` rows across users by design, and can set arbitrary claims (DB7). Credential custody is the real boundary.
- Policy evaluation still depends on `auth.uid()` and `PUBLIC` execute. Both were exercised without schema `USAGE` and worked; a future platform change would need a new decision.
- The independent audit leaves R3–R11 unresolved; R1 and R2 are resolved locally, and R3's architecture is decided but unverified. A missed case remains possible until those close and the live post-apply checks run.
- The database layer is verified only against a disposable local PostgreSQL 17.12 container over TCP. Supabase pooler/TLS behavior, the IPv6 direct host, and the still-unimplemented RLS startup assertions remain unverified; `/ready` proves connectivity, not RLS.

## Next step

**Do not request Gate G1.** Task 2 is implemented and verified locally; no further database-layer work is authorized. The policy-creation path is decided: ADR 0003 (Option A, approved 2026-12-01) removes the direct-client policy from migration 8 and keeps the bucket private. The next step requires a **separate authorization to revise migration 8** (Phase A of `docs/implementation-plans/storage-backend-controlled-access.md`); the migration file is unchanged today. After that diff is reviewed and accepted, re-run the local compatibility check with the new zero-policy assertions, then request G1. After apply, run the post-apply checks (`vector` version, role attributes, forced RLS, grant matrix, cross-user matrix, retrieval as `app_user` with no `USAGE` on `auth`, `EXPLAIN (ANALYZE, BUFFERS)`) and then R3 Stage 2 with two real users. Record every result here before calling the milestone accepted. No migration is applied before that approval.

## Task 3 - JWT authentication (2026-12-02)

**Status: COMPLETE for locally verified behavior.** `task.txt` explicitly authorized Tasks 3-9; that user decision overrides the configuration-phase gate in `AGENTS.md` 2 for this scope. No live Supabase operation occurred.

Implemented: `app/auth/` (minimal `AuthContext`, typed errors, bounded JWKS cache with rotation and stale-while-error, pinned RS256/ES256 verifier with opt-in legacy HS256, FastAPI auth dependency, owner checks), `app/db/claims.py` (transaction-local RLS claim propagation), settings and `.env.example` updates, and verifier startup wiring in `app/main.py`.

Dependencies: `PyJWT[crypto]`, `httpx`, `respx` (dev) - all already approved in `AGENTS.md` 3.1; `uv.lock` updated.

Verified: `uv run pytest -q` -> 265 passed, 3 skipped (exit 0); `uv run ruff check .` -> all checks passed (exit 0); `uv run ruff format --check .` -> 48 files formatted (exit 0); `uv run mypy app` -> success, 25 source files (exit 0). API contract A1-A4 is exercised through the full middleware/error envelope.

Not verified: live Supabase JWKS, live RLS `auth.uid()` propagation, and independent automated QA review (the delegated reviewer could not start because of a provider free-usage limit; a read-only manual review found no Critical/High defect). Details are in `report.txt`.

Next: Task 4 (migration review and local pgvector verification).

## Task 4 - Database and RLS readiness (2026-12-02)

**Status: COMPLETE for locally verified scope; live Supabase apply still requires separate approval.**

All eight migrations were reviewed. Migration 8 (`20261128120700_storage.sql`) was edited to remove the rejected `documents_storage_owner_select` policy (ADR 0003 Option A, user-approved; the file has never been applied). The bucket insert remains. A stale comment in migration 5 was corrected. Historical evidence packages were not touched.

New disposable harness: `docs/test-evidence/task4-zero-policy/`. Result: `overall=PASS`, exit 0, 26 assertions. It verifies clean apply, pgvector 0.8.7, `vector(384)`, RLS on four tables, zero storage policies, private bucket, HNSW index, function grants, denied `auth` schema access, rollback on failure, two-user RLS isolation, tenant-scoped retrieval, and the retrieval identity guard.

Not verified: live Supabase apply, live 0.8.2 compatibility, live Storage behavior. No live object was created or changed.

## Task 6 - Private document storage (2026-12-02)

**Status: COMPLETE for locally verified behavior. Live Supabase Storage is NOT VERIFIED.**

Implemented `app/storage/supabase_storage.py` against the documented Supabase Storage REST API using the approved `httpx` dependency (no new SDK). Strict bucket/path validation, server-only secret in the Authorization header, typed provider failures, delete 404 as success, signed URLs with `?download=` disposition and a 60-second configured expiry. `create_app` installs the adapter only when both `SUPABASE_URL` and `SUPABASE_SECRET_KEY` exist; otherwise upload/download returns 503. Zero client Storage policies remain in the migration set (ADR 0003).

Verified: adapter unit suite 8 passed; Task 6 API/live suite 10 passed; full regression `uv run pytest -q` 298 passed; ruff check/format and mypy all exit 0. All provider HTTP was respx-mocked; no live Supabase Storage was contacted.

Next: Task 7 (extraction, cleaning, chunking).

## Task 7 - Document processing pipeline (2026-12-02)

**Status: COMPLETE for locally verified behavior.**

Implemented modular stages (`app/rag/ingestion/*`, `app/rag/chunking/chunker.py`): bounded validation, PyMuPDF page extraction, DOCX headings/tables, UTF-8/UTF-16 TXT, conservative normalization, deterministic chunks with overlap and exact page/section metadata, and typed failure codes. Added `fail_document`/`complete_document` transitions to the Core repository.

Dependencies: PyMuPDF 2.2, python-docx 1.2.0, numpy 2.5.5 (approved; uv.lock updated).

Verified: 12 processing unit tests passed; 1 live status-transition integration test passed; full regression 311 passed; ruff check/format and mypy all exit 0 (44 source files).

Limitation: token counts are an approximate 4-chars-per-token estimate until Task 8 validates with the model tokenizer. No live Supabase.

Next: Task 8 (embeddings and persistence).

## Task 8 - Embedding generation (2026-12-02)

**Status: COMPLETE for locally verified scope.**

Implemented lazy CPU-only `EmbeddingService` with pinned model revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, normalization, 384-dimension and finite-value validation, thread-pool inference, and one encoder per service instance. Added pgvector chunk persistence with NFKC content hashes, model/revision metadata, duplicate prevention, and an ingestion service for claim -> process -> embed -> persist -> ready/failed. `create_app` uses a separate worker DSN for chunk writes and does not load a model at startup.

Dependencies: `sentence-transformers==6.3.0`, transitive `torch==2.15.0` (CUDA unavailable on this host), `numpy==2.5.5`. All approved.

Verified: embedding unit suite 13 passed with `TEST_EMBEDDING_MODEL=1`, including a real pinned-model CPU encode producing deterministic 384-dimension vectors; live persistence test 1 passed; full regression 324 passed, 1 skipped; ruff check/format and mypy exit 0. No live Supabase.

Next: Task 9 (retrieval engine).

## Tasks 8-9 and final status (2026-12-02)

**Tasks 3-9 are COMPLETE for locally verified scope.**

Task 8: lazy CPU-only MiniLM embeddings at the pinned revision, 384-dimension/finite validation, normalization, batching, thread-pool inference, pgvector chunk persistence with NFKC hashes and duplicate prevention. Real pinned model loaded locally and produced deterministic 384-dimension vectors. Live persistence test passed.

Task 9: owner-scoped `match_document_chunks` retrieval, transaction-local `hnsw.ef_search`, strict citation validation, duplicate removal, bounded context with S1..Sn labels, and a protected `POST /api/v1/retrieval` endpoint that returns context only (`answerGenerated=false`). Synthetic evaluation: recall@8=1.0, precision@8=1.0, isolation and citation integrity true (artifact in `docs/test-evidence/task9-retrieval/synthetic-evaluation.json`). Cross-task upload -> ingest -> embed -> retrieve flow passed with cross-user isolation.

Final gates: full regression with disposable DB env vars **346 passed, 1 skipped**, exit 0; offline regression **320 passed, 27 skipped**, exit 0; ruff check/format and mypy all exit 0 (88 files formatted, 53 source files type-checked).

At the Task 9 checkpoint: not verified were live Supabase migrations, RLS, Storage, JWKS, and independent automated QA review (provider free-usage limit); Task 10, frontend, deployment, and live Supabase operations had not been started. Task 10 was subsequently authorized and implemented; see the Task 10 section below and `report.txt` for section-by-section evidence.

## Task 10 - Gemini grounded answer generation (2026-12-02)

**Status: COMPLETE for locally verified scope; real Gemini API verification NOT VERIFIED.**

Implemented the generation stage with official `google-genai` SDK behind a `TextGenerator` port, nonce-fenced untrusted context prompt, citation validation against Task 9 retrieval, bounded retries/error mapping, and `POST /api/v1/answers`. No key was created or read; `/health` and retrieval remain usable without one. Dependency: `google-genai==3.6.1`.

Verified: 23 grounding/adapter unit tests, 12 API tests, 1 live mocked-provider integration test, and full regression 390 passed, 1 skipped; ruff/format/mypy exit 0. No live Gemini call. `/chat` persistence and frontend remain out of scope.

Final Task 10 gates (documentation continuation): offline `uv run pytest -q` with DB env vars unset -> 363 passed, 28 skipped, exit 0; `uv run ruff check .` -> all checks passed, exit 0; `uv run ruff format --check .` -> 101 files already formatted, exit 0; `uv run mypy app` -> success in 61 source files, exit 0. No live Gemini call was made.

Task 10 final acceptance (2026-12-02): independent `qa-security-reviewer` completed a static review with APPROVE WITH CONDITIONS. F1 (model-declared insufficient evidence returned 502) was fixed with a regression test; F3 (dead snippet setting) and F4 (hard-coded SDK timeout / aggregate deadline) were fixed; I1/I2 were cleaned up. F2 (per-user rate limiting) is explicitly deferred by PM decision under `AGENTS.md` §14 and recorded as a residual risk in `report.txt`.

Final verified commands: targeted QA-fix regression 37 passed; full live regression `uv run pytest -q` 392 passed, 1 skipped (exit 0); offline regression with DB env vars unset 365 passed, 28 skipped (exit 0); `uv run ruff check .` all checks passed (exit 0); `uv run ruff format --check .` 101 files formatted (exit 0); `uv run mypy app` success in 61 source files (exit 0).

Task 10: COMPLETE for locally verified scope. Real Gemini API behavior, model availability, live Supabase, frontend, and deployment remain NOT VERIFIED / out of scope.

## Task 11A - Backend checkpoint & frontend readiness (2026-12-02)

**Status: COMPLETE (documentation and inspection only).**

Confirmed Tasks 1-10 remain recorded as COMPLETE for locally verified scope in `report.txt` and this file. Git is not initialized (`git rev-parse` exit 128; `.git` absent) and was not initialized without approval. No backend source, migration, Supabase object, `.env`, or historical evidence was modified. One residual debug artifact (`task8_debug.log`) was left untouched pending cleanup approval.

Audited the actual implementation of `GET /health`, `GET /ready`, all six document endpoints, `POST /api/v1/retrieval`, `POST /api/v1/answers`, and the download URL endpoint. Recorded discrepancies: `/chat` persistence is not implemented (only generation-only `/answers`); deep upload container checks run during ingestion, not upload; rate-limit settings are not implemented; `AGENTS.md` §2 is stale. No backend behavior was changed.

Deliverables created under `docs/frontend-integration/`: `api-contract-audit.md`, `frontend-architecture.md`, `security-requirements.md`, `frontend-testing-plan.md`, `readiness-report.md`. No React files or frontend dependencies were created. Frontend tests are planned but NOT EXECUTED. Task 11B was not started.

## Task 11B - Frontend engineering (2026-12-02)

**Status: COMPLETE for locally verified scope.**

Created the React 19 + TypeScript + Vite + Tailwind frontend in `frontend/`, using the "Editorial Ledger" design direction: warm off-white canvas, ink typography, restrained teal/navy accent, hairline borders, tabular document data, and calm reading surfaces. Implemented sign-in, protected documents workspace (upload, list/filter/paginate, detail, retry, delete confirmation, download URL), and ask workspace (document filter, grounded answer, sanitized Markdown, validated `[S<n>]` citations, insufficient-evidence state). One typed API client; Supabase JS used for Auth only. No `/chat` UI because the backend has no conversation persistence.

Dependencies: react, react-dom, react-router-dom (explicitly required by Task 11B despite absence from AGENTS.md §3.1 - recorded conflict), @supabase/supabase-js, react-markdown, rehype-sanitize; Vite, TypeScript strict, Tailwind 3, Vitest 5.1.2, Testing Library, ESLint, Prettier. `npm audit` and `npm audit --omit=dev` both report 0 vulnerabilities.

Verified: 19 automated tests passed (5 files); lint, format check, strict typecheck and production build all exit 0; build CSS 15.16 kB and main JS 272.80 kB (gzip 87.09 kB). Playwright MCP inspected sign-in, documents and ask pages at 1280px and 375px with mocked data and a fake session; no horizontal overflow and no React runtime warnings. Only console error was expected connection refusal with no backend running.

Documentation: `docs/frontend/{implementation-report,frontend-architecture,design-system,testing-report,known-limitations}.md`. No backend source, migration, Supabase, or `.env` was modified; no live provider call or deployment occurred. Task 12 was not started.

## Task 12A - End-to-end integration preparation (2026-12-02)

**Status: COMPLETE. Inspection and documentation only.**

Audited frontend/backend compatibility using actual implementations: API base URL/CORS, Supabase Auth assumptions, Bearer propagation, upload/status/retrieval/answer/citation/error/signed-URL contracts. Recorded discrepancies without changing code (notably `/chat` vs `/answers`, upload-time vs ingestion-time validation, rate-limit deferral, stale AGENTS.md §2, and frontend refresh-once-retry gap).

Inspected disposable infrastructure: `rag-task5-postgres` is running on 127.0.0.1:15432 with pgvector 0.8.7, 4 public tables, 16 public policies, 0 storage policies, private `documents` bucket, 2 synthetic users, 0 documents/chunks. No `.env` exists; Git remains absent and was not initialized. Existing fixtures/evidence were reused; nothing was reset or deleted.

Created `docs/integration/{local-integration-plan,environment-readiness,e2e-test-matrix,security-test-plan,task12a-report}.md` and a synthetic dataset under `docs/integration/test-data/` (PDF, DOCX, TXT, invalid file, questions.json, generator script). No backend/frontend source, migration, Supabase, live API, Gemini, or deployment change occurred. Task 12B was not started.

## Task 12B - Local end-to-end integration (2026-12-02)

**Status: COMPLETE for locally verified scope.**

Created an isolated disposable PostgreSQL/pgvector container `rag-task12b-postgres` on 127.0.0.1:15433 (database `integration`, migrations applied, two synthetic users), leaving `rag-task5-postgres` untouched. Started the real FastAPI app via a local-only harness (`backend/local_integration_harness.py`) with a fake Supabase-compatible Auth/JWKS server on 8091, FakeStorage, and a deterministic fake Gemini generator; started the real Vite frontend on 5173.

Executed browser sign-in, protected routing, PDF/TXT upload, duplicate and invalid-file handling, real local ingestion (PyMuPDF -> cleaning -> chunking -> real MiniLM 384-d embeddings -> pgvector), real user-scoped retrieval, mocked grounded answer with validated citations, insufficient-evidence and invalid-citation paths, deletion, download URL request, two-user isolation, and sign-out. Responsive checks passed at 375/768/1280/1440 with no horizontal overflow.

Found and fixed a real performance defect: MiniLM model was reconstructed per query; `app/rag/embeddings/service.py` now reuses one model per encoder instance, with a regression test. Also documented that upload does not auto-schedule ingestion in production (harness-only local ingest endpoint used).

Final gates: backend 393 passed, 1 skipped, ruff/format/mypy exit 0; frontend 19 tests passed, lint/format/typecheck/build exit 0; npm audit 0 vulnerabilities. Documentation: `docs/integration/{local-e2e-results,browser-test-results,security-verification-results,integration-issues-and-fixes,task12b-final-report}.md`. No live Supabase/Gemini call, no deployment, no migration or frontend source change, no Task 12C.

## Task 12C - Hardening, QA and release readiness (2026-12-02)

Classification: LOCALLY VERIFIED - RELEASE CANDIDATE WITH CONDITIONS. Implemented frontend refresh-once-retry with single-flight refresh; implemented bounded automatic ingestion scheduling with deduplication, startup recovery and deletion-abort checks; fixed repeated MiniLM initialization; ran synthetic RAG evaluation (recall@8=1.0, precision@8=1.0, citation validity true, insufficient-evidence correct, cross-user isolation true); measured local performance; verified responsive layouts at 375/768/1280/1440 and keyboard/reduced-motion behavior.

Final gates: backend 396 passed, 1 skipped (offline 366 passed, 31 skipped), ruff/format/mypy exit 0; frontend 21 tests passed, lint/format/typecheck/build exit 0; npm audit 0 vulnerabilities. Six reports in `docs/hardening/`. Deferred conditions: live Supabase/Gemini verification, rate-limit decision, durable queue for multi-instance deployment, AUTH4, full screen-reader/Lighthouse audit. No live external operation, deployment, or Task 13 work.

## Task 13 - Registration, auth completion and responsive UI (2026-12-02)

Status: COMPLETE for locally verified scope. Root cause of two-account limitation identified: fake Auth minted tokens for any email but only two users existed in `auth.users`, causing FK failures on document insert; no `signUp()` call or registration UI existed. Implemented `signUp()` in AuthProvider, a full SignUpPage with validation/visibility/confirmation-pending state, AuthLayout, sign-in link/visibility toggle, and `/sign-up` route. Extended the fake harness with a PBKDF2 in-memory user store, duplicate rejection, DB user insertion, and GoTrue-compatible flat session response. Verified registration, confirmation-pending, login, session restoration, and two-user isolation locally. No live Supabase integration available; real sign-up not live-verified.

Playwright checked all four major routes at 320/360/375/390/430/768/1024/1280/1440/1920 widths with no horizontal overflow; final auth screenshots in `docs/test-evidence/task13-final/`. Chrome DevTools inspected signup network response; Context7 verified Supabase signUp and _sessionResponse; ClawdCursor was stopped by the user so contributed no operations. Final gates: backend 396 passed/1 skipped, frontend 27 passed, all lint/type/format/build gates exit 0, npm audit 0. Report: `docs/hardening/task13-final-report.md`.

## Task 14 - Complete responsive UI repair (2026-12-02)

Status: PASS for locally verified scope. Root cause: profile/Account/Sign out existed only in the desktop sidebar; mobile drawer had only navigation links. Rebuilt mobile navigation as a modal drawer with account email, Account heading, visible Sign out, Escape/outside-click close, focus management, scroll lock, and 44px targets; raised overlay above sticky header. Added viewport-capped dialogs and long-text wrapping. Playwright verified 44 route/viewport combinations (11 viewports x 4 routes) with zero horizontal overflow, plus drawer interactions and mobile logout. Final gates: backend 396 passed/1 skipped; frontend 29 passed; lint/type/format/build exit 0; npm audit 0. Evidence: `docs/test-evidence/task14-baseline/` and `task14-final/`; report: `docs/hardening/task14-responsive-report.md`.
