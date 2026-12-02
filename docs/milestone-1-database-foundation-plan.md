# Milestone 1 — Database Foundation: Execution Plan

**Status:** Preflight and local verification complete. Eight migrations authored; C1–C7 executed against the project (C4 failed and is remediated in the migration set, ADR 0002); C8 is user-reported (ES256, legacy HS256 retained). **Nothing has been applied to the Supabase project:** no table, role, bucket, policy, or extension exists there. Gate G1 has not been requested or passed.
**Date:** 2026-12-01 (plan written 2026-11-29)
**Design baseline:** `docs/architecture/database-design.md` (Proposed) and the D1–D13 register in `docs/architecture/architecture-decisions.md`.

## 1. Objective

Stand up the approved database foundation in the existing Supabase project — four tables, two runtime roles, forced RLS, the retrieval function, and the private storage bucket — with evidence that cross-user isolation actually holds. This must be accepted before any backend or frontend code is written, because every later layer depends on these contracts.

## 2. Scope

**In scope:** the `vector` extension, `app_user` and `app_worker` roles, the four tables with their constraints and triggers, B-tree and HNSW indexes, RLS policies, column-level grants, `match_document_chunks`, the private `documents` bucket and its policy, and the verification matrix.

**Out of scope:** FastAPI routes, Pydantic settings, the embedding model, Gemini, the React app, seed/demo data, and any deployment. Those belong to later milestones.

## 3. Prerequisites

### 3.1 Satisfied and verified during preflight

| Item | Evidence |
| --- | --- |
| Supabase project exists | Created by the user: `enterprise-ai-knowledge-assistant`, South Asia (Mumbai), Free plan. |
| Design baseline finalized | Nine documents in `docs/architecture/`, cross-referenced and consistent. |
| Settings union recorded | `AGENTS.md` §8 lists the full backend and frontend union. |
| Dependencies approved | `AGENTS.md` §3.1, with purpose and justification per package. |
| Embedding revision pinned | `1110a243fdf4706b3f48f1d95db1a4f5529b4d41` matches the current Hugging Face `sha` for `sentence-transformers/all-MiniLM-L6-v2`. |
| Gemini model default chosen | `gemini-3.8-flash` is a published stable endpoint in Google's model list. |
| Supabase key naming consistent | `docs/adr/0001-supabase-api-key-naming.md`; legacy variable names removed from all documents. |

### 3.2 Inputs and access — status at 2026-12-01

Supplied: project ref, region, `SUPABASE_URL`, the rotated `postgres` password (verified by a read-only direct connection on 2026-12-01), and authorization to inspect the project. Still not required for Milestone 1: `SUPABASE_SECRET_KEY`, `SUPABASE_PUBLISHABLE_KEY`, and the app-role passwords. Gate G1 approval is still missing.

| Input | Secret? | Why it is needed | How to provide |
| --- | --- | --- | --- |
| Project ref (e.g. `abcdefghijklmnop`) | No | Builds the direct, pooler, and JWKS hosts. | Paste in chat. |
| Region confirmation | No | Confirms latency assumption and data residency. | Paste in chat. |
| `SUPABASE_URL` (`https://<ref>.supabase.co`) | No | JWKS, Auth, Storage client. | Paste in chat. |
| `SUPABASE_SECRET_KEY` (`sb_secret_...`) | **Yes** | Storage administration after an ownership check. | Write into the local `.env` only. Never paste in chat. |
| `SUPABASE_PUBLISHABLE_KEY` (`sb_publishable_...`) | Public | Frontend Auth only; needed later, not for this milestone. | Frontend `.env` when the frontend milestone starts. |
| `postgres` database password | **Yes** | Runs migrations and DDL. | Local `.env` / secret manager only. |
| `app_user` and `app_worker` passwords | **Yes** | Runtime connections. | Generated locally; see §4.3. Never shared with an agent. |
| Direct-vs-pooler decision | No | Determines DSN shape and pool budget. | Confirm in chat after checking §4.1. |
| Authorization to inspect and apply migrations | No | The eight files are authored; reading project metadata and applying them still need explicit approval. | Approval in chat. |

No agent reads a real `.env`. Any value that is a secret is supplied out-of-band and referenced by name only.

### 3.3 Decision status

| ID | Status after preflight |
| --- | --- |
| O1 `GEMINI_MODEL` | Partially closed. `gemini-3.8-flash` verified as a published stable endpoint; access through the user's key is unverified until a key exists. |
| O2 JWKS vs HS256 | **Narrowed.** Current signing key is ECC P-256 / ES256; a previous HS256 key remains for unexpired legacy tokens. JWKS stays the default; do not enable legacy HS256 unless a legacy-token path is deliberately required. User-reported; not independently reproduced. |
| O3 pgvector version | Open by design. Resolved by the query in Gate G1, because the version determines `hnsw.iterative_scan` availability. |
| O5 embedding revision | Closed. The SHA is pinned and matches the upstream model repository. |

### 3.4 Project compatibility checks (read-only)

Run these against the project **before** any migration. None writes data or DDL. Record the output in `docs/progress.md`.

| # | Check | Statement | Pass condition |
| --- | --- | --- | --- |
| C1 | PostgreSQL version | `show server_version;` | A Supabase-supported major version; record it. |
| C2 | pgvector presence, version, schema | `select e.extversion, n.nspname from pg_extension e join pg_namespace n on n.oid = e.extnamespace where e.extname = 'vector';` and `select name, default_version, installed_version from pg_available_extensions where name = 'vector';` | Extension present; schema and version recorded. Version 0.8+ enables `hnsw.iterative_scan`. |
| C3 | Connection identity and TLS | `select current_database(), current_user, inet_server_addr(), inet_server_port(), (select ssl from pg_stat_ssl where pid = pg_backend_pid()) as ssl;` | Expected database and role; host family and TLS state recorded. |
| C4 | Schema ownership and grant option | `select nspname, pg_get_userbyid(nspowner) from pg_namespace where nspname in ('auth','extensions','public','storage');` and `select has_schema_privilege(current_user,'auth','usage with grant option'), has_schema_privilege(current_user,'extensions','usage with grant option');` | The migration role can grant `USAGE` on the extension schema. `USAGE` on `auth` is **not** required: it is unavailable to `postgres` and the migration set no longer depends on it (O20, ADR 0002). |
| C5 | `storage.objects` ownership | `select pg_get_userbyid(relowner) from pg_class where oid = 'storage.objects'::regclass;` | **Measured 2026-12-01 (R3 Stage 1):** the owner is `supabase_storage_admin`; `postgres` is not the owner, is not a member, cannot `SET ROLE`, and is not a superuser. The owner is identified, but the migration role cannot create the policy. **Resolved by decision:** ADR 0003 (Option A, approved 2026-12-01) removes the policy and keeps the bucket private; the migration revision is pending separate authorization. |
| C6 | Role-creation capability | `select rolname, rolsuper, rolcreaterole, rolbypassrls from pg_roles where rolname = current_user;` | `rolcreaterole` is true, or a role that can create `app_user`/`app_worker` is identified. |
| C7 | `auth.uid()` claims key | `select pg_get_functiondef('auth.uid()'::regprocedure);` | The definition shows whether it reads `request.jwt.claims->>'sub'` or the legacy `request.jwt.claim.sub`; the backend must set the matching key. |
| C8 | JWT signing configuration | Dashboard: Auth → JWT signing keys / legacy JWT secret. | Algorithm recorded (reported 2026-12-01: ECC P-256 / ES256; previous HS256 retained for legacy tokens); `SUPABASE_JWT_ALGORITHMS` and the JWKS/HS256 mode match. Not readable from SQL. |

C1–C7 are SQL and read-only. C8 is a dashboard setting and cannot be read from the database; record it from the project configuration. Do not paste the JWT secret or any key into chat.

## 4. Connection requirements

### 4.1 Endpoints

| Purpose | Connection | User | Notes |
| --- | --- | --- | --- |
| Migrations and DDL | Direct, `db.<ref>.supabase.co:5432` | `postgres` | DDL needs a session connection. Verify the host resolves over IPv4 from this machine; newer projects may be IPv6-first with the pooler as the IPv4 path. |
| API runtime | `DATABASE_URL` | `app_user` | `NOBYPASSRLS`; every transaction sets claims. |
| Worker runtime | `DATABASE_WORKER_URL` | `app_worker` | Must not resolve to the same role as `DATABASE_URL`. |
| Pooled alternative | Supabase pooler | `<db_user>.<ref>` | Confirm the exact username format in the dashboard. Transaction mode requires `statement_cache_size=0`, which is already the default, and forbids session-level state. The design uses only transaction-local `set_config(..., true)` and `SET LOCAL ROLE`, so it is compatible. |

`DATABASE_STATEMENT_CACHE_SIZE=0` is mandatory with a transaction-mode pooler; asyncpg prepared statements are not preserved across pooled transactions.

### 4.2 Pool budget

Free-plan limits must be measured, not assumed:

```sql
show max_connections;
select rolname, rolconnlimit from pg_roles where rolname in ('app_user', 'app_worker');
select count(*) as active_connections from pg_stat_activity;
```

Budget per API process is `DATABASE_POOL_SIZE` + `DATABASE_MAX_OVERFLOW` (default 5 + 5), plus `DATABASE_WORKER_POOL_SIZE` (default 2) per worker. The sum across all processes must stay below the pooler limit with headroom for migrations and the dashboard. Do not raise the defaults before these numbers are recorded.

### 4.3 Password provisioning

Migration 1 creates both roles **without passwords**. Passwords are then set from a local shell so the plaintext never enters shell history, SQL-editor history, this repository, or an agent context:

```powershell
psql $env:DATABASE_URL_DIRECT -c "\password app_user"
psql $env:DATABASE_URL_DIRECT -c "\password app_worker"
```

`\password` prompts without echo and sends a SCRAM verifier. The same passwords go into the local `.env` for `DATABASE_URL` and `DATABASE_WORKER_URL`.

## 5. Execution sequence

Every step is gated on the previous one. A failure stops the milestone; it is not worked around by weakening a constraint or a policy.

### Step 0 — Approval and inputs

Obtain the §3.2 inputs and explicit authorization to inspect and apply migrations. The eight files are already authored; nothing is applied before this.

### Step 1 — Privilege preflight (read-only in effect)

The migration role must be able to create roles and grant `USAGE` on the extension schema. Creating a policy on `storage.objects` is **no longer a requirement**: ADR 0003 removes that policy, and R3 Stage 1 measured that `postgres` cannot create it anyway. The policy probe below is retained as a diagnostic, not as a pass condition. `USAGE` on `auth` is **not** a requirement: `postgres` cannot grant it and the migration set does not need it (ADR 0002). Probe each capability inside a transaction and roll back, so nothing changes. `app_user` does not exist before migration 1, so the probes use a temporary role; `CREATE ROLE` and `CREATE POLICY` are transactional in PostgreSQL.

```sql
-- 1. Create a role and grant schema usage, resolving the pgvector schema the
--    same way migration 1 does.
begin;
create role m1_probe_role nologin;
grant usage on schema auth to m1_probe_role;
do $$
declare
  v_schema text;
begin
  select n.nspname into v_schema
  from pg_extension e
  join pg_namespace n on n.oid = e.extnamespace
  where e.extname = 'vector';
  if v_schema is null then
    raise exception 'pgvector extension "vector" is not installed';
  end if;
  execute format('grant usage on schema %I to m1_probe_role', v_schema);
end;
$$;
rollback;
```

```sql
-- 2. Create a policy on storage.objects.
begin;
create policy m1_privilege_probe on storage.objects
  for select to authenticated using (false);
rollback;
```

```sql
-- 3. Is pgvector installed, and where? If absent, confirm it is available.
select e.extversion, n.nspname
from pg_extension e join pg_namespace n on n.oid = e.extnamespace
where e.extname = 'vector';

select name, default_version, installed_version
from pg_available_extensions where name = 'vector';
```

**Original pass condition (superseded):** probes 1 and 2 succeed and probe 3 reports the extension. **Fail:** record the owning role and which role can perform the operation, then adjust the migration role or the statement. If pgvector is already installed (the normal Supabase case), migration 1's `create extension if not exists` is a no-op and no extension-creation privilege is needed; do not drop and recreate it to test. Do not skip the storage policy — without it the bucket has no access control. (This paragraph is the original pre-measurement condition. The instruction about the `auth` usage grant is **superseded**: that grant cannot be made by `postgres` and is no longer required — see the measured result below and ADR 0002. The storage-policy instruction is also **superseded** by ADR 0003: the policy is removed, zero policies is the intended state, and the backend is the authorization control.)

**Measured 2026-11-29 (project `pxugvuryukxaamlcpeln`):** this pass condition is insufficient and must not be used to clear Gate G1.

- Probe 1 does not fail on the `auth` grant — it **warns**. `postgres` holds `USAGE` on `auth` without grant option, so `grant usage on schema auth to <role>` returns `WARNING: no privileges were granted for "auth"`, leaves `nspacl` unchanged, and `has_schema_privilege` stays false. The same happens when granting to `PUBLIC`. Migration 1's `exception when insufficient_privilege` never fires.
- Probe 2 (policy on `storage.objects`) is **not a valid conclusion**: it succeeded in a transaction whose execution role was not recorded, and R3 Stage 1 showed it is not reproducible as `postgres` (ADR 0003). `insert into storage.buckets` succeeds by table privilege.
- Probe 3: pgvector is **not** installed on this project; it is available at `0.8.2`. `create extension vector with schema extensions` succeeds in a rolled-back transaction, so migration 1 can install it.
- A `language plpgsql` function calling `auth.uid()` failed for a role without `USAGE` on `auth` (`42501 permission denied for schema auth`). `match_document_chunks` had exactly that shape before O20, so it would have failed for `app_user` on first call. The function now calls `public.app_current_user_id()` and the local suite confirms the call succeeds under that condition.
- RLS policies are unaffected: their expressions are parsed when `postgres` creates them.

**Pass after O20:** `USAGE` on `auth` is not required. The migration set removes that dependency: `match_document_chunks` calls `public.app_current_user_id()`, and migration 1 no longer grants on `auth`. Local evidence: `app_user` has no `USAGE` on `auth`, yet the accessor, RLS, and retrieval all succeed (61 behavioral + 35 structural assertions, 0 failures). The live post-apply check is the same call as `app_user` on the project. See ADR 0002 and `docs/progress.md`.

### Step 2 — Author migrations 1–8

The eight forward-only files exist in `supabase/migrations/`, in the order given by `database-design.md` §11: extensions and roles, tables, functions and triggers, indexes, RLS policies, grants, retrieval function, storage. Confirm the filenames and order before applying; do not edit a file after it is applied. No passwords in any migration.

### Step 3 — Apply to a disposable target first

Apply on a local Supabase instance or a disposable branch, then on the project. Record the full output. Re-run the set once to confirm the role-creation guard is idempotent and the rest is a no-op.

### Step 4 — Roles and RLS

Verify role attributes, forced RLS on all four tables, and the policy inventory. Run the cross-user matrix from `database-design.md` §12.4 with `SET LOCAL ROLE app_user` and claims for user A and user B. A cross-user read, write, or delete must fail; a cross-user request through the API layer must later return 404, not 403.

### Step 5 — Constraints and cascades

Run the §12.2 and §12.3 cases: duplicate hashes, invalid status transitions, `failed` without `error_code`, 383/385-dimension vectors, cross-user composite foreign keys, and cascade deletes from documents to chunks and conversations to messages.

### Step 6 — Retrieval function

Verify the signature, `security invoker`, pinned `search_path`, parameter validation (`22004` for null required arguments, `22023` for out-of-range), that filters are applied before `LIMIT`, and that a caller cannot retrieve another user's chunks. Confirm the body calls `public.app_current_user_id()` and contains no `auth.uid()` reference. Call retrieval as `app_user` while `has_schema_privilege('app_user','auth','usage')` is false. Capture `EXPLAIN (ANALYZE, BUFFERS)` on seeded data.

### Step 7 — Storage bucket

Create the private `documents` bucket. Create **no** storage policy (ADR 0003). Confirm the bucket is not public, that `anon` and `authenticated` cannot read or write directly under zero policies, and that the `{user_id}/{document_id}/{uuid}.{ext}` path convention is enforced by the backend rather than trusted from the client.

### Step 8 — Connection smoke test

Connect as `app_user` and as `app_worker` with the real DSNs. Confirm `current_user`, `rolbypassrls = false`, that RLS filters rows, and that the startup assertions described in `database-design.md` §5.6 would pass. Confirm the two DSNs resolve to different roles.

### Step 9 — Evidence and acceptance

Record every command, its output, and any deviation in `docs/progress.md`. The milestone is accepted only when every gate below has a recorded pass.

## 6. Verification gates

| Gate | Check | Pass condition |
| --- | --- | --- |
| G1 | `select extname, extversion from pg_extension where extname = 'vector';` | Extension present; version recorded, which closes O3. |
| G2 | `select relname, relrowsecurity, relforcerowsecurity from pg_class where relname in ('documents','document_chunks','conversations','messages');` | Both columns true for all four rows. |
| G3 | `select rolname, rolsuper, rolbypassrls, rolcanlogin, rolinherit from pg_roles where rolname in ('app_user','app_worker');` | `rolsuper=false`, `rolbypassrls=false`, `rolcanlogin=true`, `rolinherit=false`. |
| G4 | `\dp` on each table | `anon` and `authenticated` have no application grants; `app_user` and `app_worker` have exactly the intended column-level grants. |
| G5 | Cross-user matrix as `app_user` | Zero rows for another user's data; writes and deletes rejected. |
| G6 | `app_worker` matrix | Job rows visible without claims; messages never visible; owner chunks visible only under matching claims. |
| G7 | Constraint and cascade suite | Each case returns the documented SQLSTATE (`23505`, `23503`, `23514`). |
| G8 | Retrieval function | Correct results, correct ordering, parameter errors, no cross-user rows; accessor works with no `USAGE` on `auth`. |
| G9 | Connection smoke test | Expected `current_user`, RLS active, distinct roles for the two DSNs. |

**Gate status:** G1–G9 have **not** run against the Supabase project. The local suite (98 assertions, 0 failures) proves the migration set is internally consistent under a Supabase-shaped local cluster; it does not satisfy a project gate. Gate G1 remains closed until the migrations are applied with explicit approval.

## 7. Rollback

Migrations are forward-only and the database is empty, so rollback is "drop and recreate": drop the four tables, the function, the bucket policy, and the two roles, then re-apply. No user data exists to preserve. Once real data exists, this changes: rollback becomes a new forward migration, never an edit to an applied file.

## 8. Risks and open questions

| Risk | Impact | Handling |
| --- | --- | --- |
| `auth` schema and `storage.objects` are owned by Supabase-managed roles. | `auth` grants cannot be made by `postgres`; storage policy creation could fail. | C4 measured and resolved by O20 (no `auth` dependency). C5 measured that `storage.objects` is owned by `supabase_storage_admin` and that `postgres` cannot create the policy. ADR 0003 (Option A, 2026-12-01) removes the policy and keeps the bucket private; the migration revision is pending separate authorization. |
| Free-plan connection limits are unknown. | Pool exhaustion under load. | Measure in §4.2 before fixing pool sizes; keep headroom. |
| Direct host may be IPv6-only. | Migrations cannot connect from an IPv4-only network. | Check resolution first; use the pooler or an IPv4 add-on if needed. |
| pgvector version may predate `iterative_scan`. | Filtered HNSW recall may degrade. | Record the version in G1; treat iterative scan as conditional. |
| `ALTER DEFAULT PRIVILEGES` applies to the migration role's objects only. | Supabase's broad grants to `authenticated` may persist. | Run the revokes explicitly and inspect `\dp` (G4) rather than trusting defaults. |
| Verification is self-run. | A missed case is not caught independently. | The independent QA review is still blocked; treat the first matrix run as provisional. |

## 9. What this plan does not prove

No SQL has run **against the Supabase project**. The migration set has run locally in a Supabase-shaped cluster, including RLS, constraints, cascades, retrieval, and the pre-ADR-0003 storage policy, but that does not prove the deployed environment. Gates G1–G9 remain unexecuted on the project. Performance and recall at realistic scale are unmeasured. Security review is not independent. Nothing here should be described as working until that evidence exists.
