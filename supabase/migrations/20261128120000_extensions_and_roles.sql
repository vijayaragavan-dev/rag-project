-- 20261128120000_extensions_and_roles.sql
--
-- Milestone 1 — Database Foundation.
-- pgvector, the two runtime roles, and the schema privileges they need.
--
-- No passwords appear here. Provision them out-of-band with `\password`
-- (docs/milestone-1-database-foundation-plan.md §4.3). A password in a
-- migration would live in the migration history and in every clone of this
-- repository.
--
-- Both roles are NOBYPASSRLS and NOINHERIT, and neither owns a table. Those
-- three facts are what make FORCE ROW LEVEL SECURITY meaningful for them.

-- Supabase installs extensions into a dedicated `extensions` schema; a stock
-- PostgreSQL installs into the current schema. Choose deliberately instead of
-- relying on the default, so `vector` lands where the retrieval function and
-- the role search_path expect it.
do $$
begin
  if exists (select 1 from pg_namespace where nspname = 'extensions') then
    execute 'create extension if not exists vector with schema extensions';
  else
    execute 'create extension if not exists vector';
  end if;
end;
$$;

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'app_user') then
    create role app_user login noinherit nosuperuser nobypassrls nocreatedb nocreaterole;
  end if;

  if not exists (select 1 from pg_roles where rolname = 'app_worker') then
    create role app_worker login noinherit nosuperuser nobypassrls nocreatedb nocreaterole;
  end if;
end;
$$;

grant usage on schema public to app_user, app_worker;

-- Deliberately NO grant of USAGE on schema auth to either app role.
--
-- On Supabase the `auth` schema is owned by supabase_admin, not by the role
-- that applies migrations. `grant usage on schema auth` there is not an error:
-- it emits WARNING: no privileges were granted, leaves the ACL unchanged, and
-- returns success. A guarded grant therefore cannot fail loudly and would leave
-- the migration claiming a privilege it never obtained.
--
-- The runtime path does not need it. RLS policy expressions are parsed when
-- they are created and call auth.uid() by OID, so they keep working without
-- schema USAGE. The one call-time dependency was match_document_chunks, which
-- now calls public.app_current_user_id() (20261128120600) instead of auth.uid().
-- See docs/adr/0002-identity-accessor-without-auth-schema-usage.md.

-- Resolve the installed extension schema once and give both roles a search_path
-- that can resolve the vector type and its operators. Without it, an ad-hoc
-- `::vector` cast or a `<=>` comparison fails for a role whose default
-- search_path omits the extension schema. The schema name is interpolated with
-- %I, never concatenated raw.
do $$
declare
  v_schema text;
begin
  select n.nspname
    into v_schema
  from pg_extension e
  join pg_namespace n on n.oid = e.extnamespace
  where e.extname = 'vector';

  if v_schema is null then
    raise exception 'pgvector extension "vector" is not installed';
  end if;

  -- The role search_path below is useless without USAGE on the schema that
  -- holds the type and its operators. On Supabase that schema is `extensions`
  -- and it is granted to named roles, not to PUBLIC, so a newly created role
  -- cannot resolve `vector` or `<=>` until this grant exists.
  begin
    execute format('grant usage on schema %I to app_user, app_worker', v_schema);
  exception when insufficient_privilege then
    raise exception
      'cannot grant USAGE on extension schema %; run "grant usage on schema % to app_user, app_worker" as a role with grant option on it',
      v_schema, quote_ident(v_schema)
      using errcode = '42501';
  end;

  execute format('alter role app_user set search_path = public, %I, pg_temp', v_schema);
  execute format('alter role app_worker set search_path = public, %I, pg_temp', v_schema);
end;
$$;
