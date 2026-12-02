-- 20261128120500_grants.sql
--
-- Milestone 1 — Database Foundation.
-- Table and column privileges for the two runtime roles, plus the revokes that
-- keep Supabase's client roles out of the application tables.
--
-- Function privileges are deliberately NOT here. match_document_chunks is
-- created in 20261128120600, so its REVOKE/GRANT statements live in that file
-- to keep the dependency order valid. Trigger functions keep PostgreSQL's
-- default PUBLIC EXECUTE; this file must not revoke that without re-granting,
-- or triggers would stop firing for the app roles.

-- ---------------------------------------------------------------------------
-- Keep anon and authenticated out of application data
-- ---------------------------------------------------------------------------

-- Supabase may grant broad default privileges on new tables to these roles.
-- Revoke explicitly and verify with \dp; do not rely on defaults.
revoke all on public.documents, public.document_chunks,
  public.conversations, public.messages from anon;
revoke all on public.documents, public.document_chunks,
  public.conversations, public.messages from authenticated;

alter default privileges in schema public
  revoke all on tables from anon, authenticated;
alter default privileges in schema public
  revoke all on sequences from anon, authenticated;
alter default privileges in schema public
  revoke all on functions from anon, authenticated;

-- ---------------------------------------------------------------------------
-- app_user: request path
-- ---------------------------------------------------------------------------

grant select, insert, delete on public.documents to app_user;

-- Lifecycle columns only. The request path must not be able to rewrite
-- storage_path, content_hash, filename, mime_type, or user_id.
grant update (
  status, error_code, error_message, processing_started_at,
  ingested_at, chunk_count, updated_at
) on public.documents to app_user;

-- Read-only: only the worker writes chunks.
grant select on public.document_chunks to app_user;

grant select, insert, delete on public.conversations to app_user;
grant update (title, updated_at) on public.conversations to app_user;

grant select, insert on public.messages to app_user;
-- Column-limited to citations so the redaction path cannot rewrite answer text,
-- role, or token counts. The immutability trigger restricts even this column.
grant update (citations) on public.messages to app_user;

-- ---------------------------------------------------------------------------
-- app_worker: ingestion, stale sweep, deletion reconciliation
-- ---------------------------------------------------------------------------

grant select on public.documents to app_worker;
grant update (
  status, error_code, error_message, ingestion_attempts,
  processing_started_at, ingested_at, page_count, chunk_count,
  metadata, updated_at
) on public.documents to app_worker;
grant delete on public.documents to app_worker;

grant select, insert, delete on public.document_chunks to app_worker;

-- No grants on conversations or messages. Citation redaction happens in the
-- request transaction that sets 'deleting', before any storage call.

-- ---------------------------------------------------------------------------
-- auth.uid() execution (RLS policy path only)
-- ---------------------------------------------------------------------------

-- auth.uid() is platform-owned. On Supabase the `auth` schema belongs to
-- supabase_admin and the migration role holds USAGE on it without grant
-- option (measured, C4). The function's owner and ACL have not been measured,
-- so the migration must not depend on the migration role's ability to grant
-- on it. Measured behaviour of the old conditional GRANT in a local
-- PostgreSQL 17.12 cluster, run as a non-owner:
--   * PUBLIC EXECUTE present -> the branch never fires (dead code);
--   * PUBLIC revoked, grantor holds EXECUTE without grant option ->
--     WARNING "no privileges were granted", the migration continues, and
--     the policy path is left broken;
--   * PUBLIC revoked, grantor holds no EXECUTE ->
--     ERROR 42501 "permission denied for function uid" mid-file.
-- None of those is an acceptable control, and the middle one is silent.
--
-- No application function body calls auth.uid() at call time any more:
-- match_document_chunks uses public.app_current_user_id() (20261128120600)
-- because the app roles have no USAGE on schema auth. RLS policy expressions
-- are parsed when they are created and call auth.uid() by OID; they need no
-- schema USAGE either, but they do need EXECUTE on the function when a row is
-- checked, and that currently comes from the platform's default PUBLIC grant.
--
-- This block is therefore a read-only assertion: it verifies that both app
-- roles can execute the function and stops the migration with an actionable
-- message if they cannot. It performs no GRANT and no REVOKE. Do not turn it
-- back into a conditional grant; see audit item R1.
--
-- ADR 0003 removed the storage.objects SELECT policy from migration 8; zero
-- client storage policies is the intended state. `authenticated` is a platform
-- role and is outside this assertion, which covers the two application roles
-- only.
do $$
declare
  v_missing text;
begin
  select string_agg(r.role_name, ', ' order by r.role_name)
    into v_missing
  from (values ('app_user'), ('app_worker')) as r(role_name)
  where not has_function_privilege(r.role_name, 'auth.uid()', 'EXECUTE');

  if v_missing is not null then
    raise exception
      'auth.uid() is not executable by %. As the function owner (on Supabase, a platform role such as supabase_admin), run: grant execute on function auth.uid() to %;',
      v_missing, v_missing
      using
        errcode = '42501',
        hint = 'The migration role does not own this function and must not retry until the owner grants EXECUTE.';
  end if;
end;
$$;
