-- Local-only stand-ins for the Supabase-managed objects the migrations depend on.
-- NOT part of the project schema and never applied to Supabase.
-- Idempotent so it can be applied to more than one scratch database.

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    create role anon nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    create role authenticated nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then
    create role service_role nologin bypassrls;
  end if;
end;
$$;

create schema if not exists auth;

create table if not exists auth.users (id uuid primary key);

-- Mirrors Supabase's auth.uid() as measured in C7: legacy request.jwt.claim.sub
-- first, current request.jwt.claims JSON second.
create or replace function auth.uid() returns uuid
language sql
stable
as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim.sub', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb) ->> 'sub'
  )::uuid
$$;

-- Supabase grants USAGE on auth to its own client roles, never to the custom
-- app roles. Do not grant it to app_user/app_worker here: the suite must fail
-- if the migrations reintroduce a call-time dependency on auth.uid().
grant usage on schema auth to anon, authenticated, service_role;

create schema if not exists storage;

create table if not exists storage.buckets (
  id text primary key,
  name text not null,
  public boolean not null default false
);

create table if not exists storage.objects (
  id uuid primary key default gen_random_uuid(),
  bucket_id text not null,
  name text not null,
  owner uuid
);

alter table storage.objects enable row level security;

-- Supabase: storage.foldername('a/b/c.txt') -> {a,b}
create or replace function storage.foldername(name text) returns text[]
language sql
immutable
as $$
  select (string_to_array(name, '/'))[1:greatest(array_length(string_to_array(name, '/'), 1) - 1, 0)]
$$;

grant usage on schema storage to anon, authenticated, service_role;
grant select on storage.objects to authenticated;
grant select, insert, update, delete on storage.buckets to service_role;
