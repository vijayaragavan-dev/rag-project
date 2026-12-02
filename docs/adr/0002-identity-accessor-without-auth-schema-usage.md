# ADR 0002 — Identity accessor without `USAGE` on schema `auth`

- **Status:** Accepted
- **Date:** 2026-12-01
- **Deciders:** Project manager
- **Supersedes:** None
- **Related:** C4 in `docs/progress.md`; O20 in the open-decision register; `20261128120000_extensions_and_roles.sql`; `20261128120600_match_document_chunks.sql`

## Context

`match_document_chunks` is the only runtime path that resolves an identity inside a function body. It guarded retrieval with:

```sql
if auth.uid() is distinct from p_user_id then
  raise exception 'p_user_id does not match the authenticated user' using errcode = '42501';
end if;
```

`auth.uid()` lives in schema `auth`. On the Supabase project (`pxugvuryukxaamlcpeln`) that schema is owned by `supabase_admin`. The migration role `postgres` holds `USAGE` on it but **not** `USAGE WITH GRANT OPTION`, so it cannot pass the privilege on to `app_user` or `app_worker`.

The failure mode is not an error. `GRANT USAGE ON SCHEMA auth TO app_user` emits:

```text
WARNING:  no privileges were granted for "auth"
```

and returns success with `nspacl` unchanged. Migration 1 originally wrapped the grant in `exception when insufficient_privilege`; that handler can never fire for this statement, so the migration would report success while both roles still lacked the privilege. The defect was found by read-only check C4 before any migration was applied.

Impact, measured on the project and reproduced locally:

- A PL/pgSQL body that names `auth.uid()` is compiled on first execution **as the calling role**. A role without `USAGE` on `auth` receives `42501 permission denied for schema auth`. `match_document_chunks` has exactly that shape, so it would fail for `app_user` on the first chat request, not at migration time.
- A SQL-language body that names `auth.uid()` fails the same way during startup, so changing the language does not avoid the dependency.
- RLS policy expressions are **not** affected. The policy is parsed when the migration role creates it, and query-time evaluation calls the function by OID without re-resolving the schema. A role with no `USAGE` on `auth` selected from a table whose policy uses `auth.uid()` and received 0 rows, not an error.

## Evidence

Live project, read-only checks on 2026-11-29:

| Fact | Measured value |
| --- | --- |
| PostgreSQL | `17.12` (`server_version_num` 170012) |
| `auth` owner | `supabase_admin` |
| `postgres` privilege on `auth` | `USAGE` only (`postgres=U/supabase_admin`), no grant option |
| Grant to a probe role | Warning, no ACL change, `has_schema_privilege` stays false |
| Grant to `PUBLIC` | Same warning; no effect |
| `extensions` owner / privilege | `postgres`, `USAGE WITH GRANT OPTION`; grants work |
| `auth.uid()` definition | Coalesces `request.jwt.claim.sub` first, then `request.jwt.claims->>'sub'` |
| RLS with no schema `USAGE` | 0 rows, no error (policy path is safe) |
| Retrieval-shaped function with no schema `USAGE` | `42501` at first call (reproduced) |

Every DDL probe ran inside an explicit transaction and was rolled back. Post-probe residue was verified clean. No project object was created.

Local reproduction, 2026-12-01: a fresh PostgreSQL 17.12 + pgvector 0.8.7 container, Supabase-shaped stubs, all eight migrations, and no grant of `USAGE` on `auth` to either app role. `has_schema_privilege('app_user','auth','usage')` is false, matching the project.

## Decision

The runtime identity accessor is a project-owned function in `public`:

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

`match_document_chunks` calls `public.app_current_user_id()` instead of `auth.uid()`. Migration 1 no longer attempts the `auth` grant and explains why. `20261128120500_grants.sql` now asserts, read-only, that both application roles can execute `auth.uid()` for the policy path, and fails with an actionable message instead of attempting a grant whose outcome depends on an unmeasured platform ACL (audit item R1). No application function body depends on `auth.uid()`.

### Why this shape

- **`language sql`** avoids PL/pgSQL name resolution at first execution. The body references only `pg_catalog` settings and types, so no non-`pg_catalog` schema privilege is needed.
- **`security invoker`** is mandatory. The claims are session state of the caller. A `SECURITY DEFINER` helper would read the owner's settings and could become an impersonation primitive.
- **Fixed `search_path = public, pg_temp`** prevents a caller-controlled path from shadowing anything the body resolves. The body is schema-qualified where it matters and uses no user-defined object.
- **Claim order mirrors `auth.uid()`**: legacy `request.jwt.claim.sub` first, JSON `request.jwt.claims->>'sub'` second. The backend currently sets the JSON key, so the fallback is the path in use; the legacy key is honoured for compatibility.
- **Missing or empty claims return `NULL`**, so the `is distinct from p_user_id` guard fails closed with `42501`.
- **Malformed values still raise `22P02`.** The final `::uuid` cast preserves the existing UUID validation; an invalid claim is never coerced to a valid identity.
- **Execute is narrow.** `PUBLIC`, `anon`, and `authenticated` are revoked; only `app_user` is granted. `app_worker` does not call the accessor and is not granted it. The function is owned by the migration role, not by an app role.

### Policies stay on `auth.uid()`

The RLS policies are unchanged. They are parsed at creation, work without schema `USAGE` (measured on both the project and the local cluster), and are the platform's expected contract. Rewriting fourteen policies to use the helper would expand the change surface and require granting the helper to `app_worker` and `authenticated` for the storage policy, without removing a demonstrated risk. If a future PostgreSQL change makes policy evaluation re-resolve `auth`, that is a separate ADR.

## Alternatives considered

1. **Obtain `USAGE` on `auth` from `supabase_admin`.** Rejected as the primary fix. It depends on a platform-managed credential the project does not hold, cannot be expressed in the migration, and would make a successful deployment depend on a manual dashboard step. It also leaves the misleading guard in place.
2. **Ask Supabase support to grant `USAGE` to the app roles.** Same operational dependency as (1), with a support round-trip before the first chat request.
3. **Move `match_document_chunks` to `language sql`.** Rejected: measured to fail identically at startup (`42501`).
4. **Wrap the guard in a `SECURITY DEFINER` function owned by a role with `auth` access.** Rejected: introduces privilege escalation and makes the identity source the owner's session rather than the caller's; also violates the project rule against unjustified `SECURITY DEFINER`.
5. **Use the `service_role` connection for retrieval.** Rejected: bypasses RLS and removes the database's last line of defense.
6. **Copy the claim-reading expression inline into `match_document_chunks`.** Workable but duplicates the identity contract; a single function is testable in isolation and keeps the coalesce order in one place. This ADR selects the function.
7. **Rewrite all RLS policies to the helper.** Rejected for this change: larger blast radius, extra grants (`app_worker`, `authenticated`), and no measured benefit.

## Consequences

- Migration 1 no longer contains a grant that cannot succeed. Its success no longer implies a privilege it does not have.
- Migration 7 owns the accessor and its privileges; the retrieval function's `search_path` still includes the extension schema and now resolves the helper through `public`.
- No table, column, index, policy, trigger, or storage object changes. Migration order is unchanged.
- `app_user` needs `EXECUTE` on the helper and `USAGE` on `public` (already granted). It still needs no privilege on `auth`.
- Policy evaluation still uses `auth.uid()`; `app_worker` and `app_user` continue to rely on `PUBLIC` execute for that path, which Supabase provides by default and which was exercised in the live probe. `20261128120500_grants.sql` asserts that dependency read-only and stops with an actionable message if the privilege is ever absent, instead of attempting a `GRANT` whose outcome depends on an unmeasured platform ACL: dead code, silent no-op, or mid-file error (audit item R1).
- A future change to the claim format or key must update this one function; the local suite covers both keys.

## Verification

Executed 2026-12-01 in a disposable PostgreSQL 17.12 + pgvector 0.8.7 container, from an empty database, with all eight migrations applied in order and no `USAGE` on `auth` for either app role.

| Suite | Assertions | Result |
| --- | --- | --- |
| `20_behaviour.sql` (behavioural, including O20 cases) | 61 | 61 passed, 0 failed |
| `30_structure.sql` (structural and privilege invariants) | 35 | 35 passed, 0 failed |
| `40_plan.sql` (storage-path assertions plus plans) | 2 | 2 passed, 0 failed |
| **Total** | **98** | **98 passed, 0 failed** |

The recorded pre-change baseline was 77 assertions (46 behavioural + 31 structural) plus 2 plan assertions. The behavioural file's raw call count includes its two helper definitions; executed `ok:` notices are the authoritative count above.

Audit remediation R1 (2026-12-01) later added `supabase/tests/r1_auth_uid_privilege.sql` with two assertions, so the current local total is 100. That run also replaced the conditional `auth.uid()` grant with the read-only assertion described above; see `docs/security-audit-remediation.md`.

O20-specific cases that pass:

- Legacy `request.jwt.claim.sub` extraction; JSON `request.jwt.claims->>'sub'` fallback; legacy-wins precedence.
- Empty and missing claims return `NULL`.
- Malformed UUID in either key raises `22P02`.
- Accessor, RLS, and retrieval all execute as `app_user` with no `USAGE` on `auth`.
- A PL/pgSQL wrapper can call the accessor under the same condition.
- Owner retrieval returns only own ready chunks; a second user retrieves zero; a pending document's chunk is excluded; the document filter cannot surface it; top-k is honoured.
- `app_worker` cannot execute the retrieval function.
- Structural checks: SQL language, `STABLE`, `SECURITY INVOKER`, pinned `search_path`, migration-role ownership, execute granted to `app_user` only (not `PUBLIC`/`anon`/`authenticated`/`app_worker`), no `auth.uid()` in `match_document_chunks`, no schema `USAGE` on `auth`.

`40_plan.sql` shows the HNSW index still chosen for the retrieval query with `enable_seqscan=off`; the function plan completes in milliseconds on 3,000 seeded chunks. It is not a representative scale measurement.

## Remaining limitations

- **Not applied to Supabase.** The corrected migrations exist only in the repository. No table, role, bucket, or policy exists in the project.
- **Local pgvector is 0.8.7; the project offers 0.8.2.** The retrieval SQL uses no 0.8.7-only feature, but the first live call is the real compatibility check.
- **C8 is user-reported, not independently reproduced.** The current signing key is ECC P-256 / ES256; a previous HS256 key remains for verification of unexpired legacy tokens. This record does not claim the dashboard was inspected by an agent.
- **Independent QA is not complete.** The local suite is self-run. The `qa-security-reviewer` review status is recorded in `docs/progress.md`; without it, the change is reviewed by the project manager only.
- **Worker claim custody remains the boundary.** `app_worker` can still set arbitrary claims; this ADR does not change that.
- **Policy evaluation still depends on `auth.uid()`.** The live probe showed it works without schema `USAGE`; a future platform change would require revisiting the policy path.

## Status of this record

The accessor design is **decided and implemented in the migration set**. Local verification is **complete**. Live deployment is **not done**, and Gate G1 has **not** been requested or passed.
