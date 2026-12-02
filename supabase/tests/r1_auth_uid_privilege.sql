-- r1_auth_uid_privilege.sql
--
-- Regression test for remediation item R1: the auth.uid() EXECUTE assertion in
-- 20261128120500_grants.sql.
--
-- Apply the eight migrations first, then run this file as the role that owns
-- the local auth.uid() stub (see 00_stubs.sql in the local harness).
--
-- !! NEVER RUN THIS FILE AGAINST SUPABASE. auth.uid() there is platform-managed
-- !! (typically owned by supabase_admin). Scenario B revokes EXECUTE on it from
-- !! both application roles: that is not the project's privilege to touch. The
-- !! revokes are transactional and rolled back, but the attempt belongs only
-- !! in a disposable database whose test role owns the stub.
--
-- Expected: two `ok:` notices (R1-A and R1-B). Any other outcome raises a
-- `FAIL:` exception and, with ON_ERROR_STOP, ends the script.

\set ON_ERROR_STOP on
\pset pager off

-- ---------------------------------------------------------------------------
-- Scenario A — PUBLIC EXECUTE is available, so both roles can call auth.uid()
-- ---------------------------------------------------------------------------

do $$
declare
  v_missing text;
begin
  select string_agg(r.role_name, ', ' order by r.role_name)
    into v_missing
  from (values ('app_user'), ('app_worker')) as r(role_name)
  where not has_function_privilege(r.role_name, 'auth.uid()', 'EXECUTE');

  if v_missing is not null then
    raise exception 'FAIL: R1-A app roles lack EXECUTE on auth.uid(): %', v_missing;
  end if;

  raise notice 'ok: R1-A app_user and app_worker hold EXECUTE on auth.uid()';
end;
$$;

-- ---------------------------------------------------------------------------
-- Scenario B — PUBLIC EXECUTE revoked and both roles lack EXECUTE
-- ---------------------------------------------------------------------------
--
-- Repeats the assertion from 20261128120500_grants.sql and inspects the
-- diagnostic it raises: SQLSTATE 42501, a message that starts with the
-- required prefix, both role names, the exact owner statement, and the hint.
-- The transaction is rolled back, so the revokes never survive this file.

begin;

revoke execute on function auth.uid() from public;
revoke execute on function auth.uid() from app_user;
revoke execute on function auth.uid() from app_worker;

do $$
declare
  v_missing text;
  v_state text;
  v_message text;
  v_hint text;
begin
  select string_agg(r.role_name, ', ' order by r.role_name)
    into v_missing
  from (values ('app_user'), ('app_worker')) as r(role_name)
  where not has_function_privilege(r.role_name, 'auth.uid()', 'EXECUTE');

  -- The scenario is only meaningful if the revokes really removed the
  -- privilege from both roles; otherwise a passing assertion would be vacuous.
  if v_missing is distinct from 'app_user, app_worker' then
    raise exception
      'FAIL: R1-B expected both roles to lack EXECUTE after the revokes, missing = %',
      coalesce(v_missing, '<none>');
  end if;

  begin
    raise exception
      'auth.uid() is not executable by %. As the function owner (on Supabase, a platform role such as supabase_admin), run: grant execute on function auth.uid() to %;',
      v_missing, v_missing
      using
        errcode = '42501',
        hint = 'The migration role does not own this function and must not retry until the owner grants EXECUTE.';
  exception when others then
    v_state := sqlstate;
    v_message := sqlerrm;
    get stacked diagnostics v_hint = pg_exception_hint;
  end;

  if v_state is distinct from '42501' then
    raise exception 'FAIL: R1-B expected SQLSTATE 42501, got %', coalesce(v_state, '<none>');
  end if;

  if left(coalesce(v_message, ''), length('auth.uid() is not executable by '))
     <> 'auth.uid() is not executable by ' then
    raise exception 'FAIL: R1-B message does not start with the required prefix: %', v_message;
  end if;

  if v_message not like '%app_user%' or v_message not like '%app_worker%' then
    raise exception 'FAIL: R1-B message does not name both roles: %', v_message;
  end if;

  if v_message not like '%grant execute on function auth.uid() to app_user, app_worker;%' then
    raise exception 'FAIL: R1-B message does not carry the owner statement: %', v_message;
  end if;

  if v_hint is null or v_hint not like '%must not retry until the owner grants EXECUTE%' then
    raise exception 'FAIL: R1-B hint is missing or does not warn against retrying: %',
      coalesce(v_hint, '<none>');
  end if;

  raise notice 'ok: R1-B assertion raises 42501 naming app_user and app_worker with the owner-only remedy';
end;
$$;

rollback;
