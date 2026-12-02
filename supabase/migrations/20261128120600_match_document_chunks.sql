-- 20261128120600_match_document_chunks.sql
--
-- Milestone 1 — Database Foundation.
-- The single retrieval entry point, its ownership guard, and its privileges.
--
-- security invoker keeps RLS active. The explicit p_user_id predicate is the
-- control that survives a future role change or a service-role connection; the
-- app_current_user_id() guard makes a mismatched identity fail closed.
--
-- search_path includes the platform's extension schema because the <=> operator
-- and the vector type live there on Supabase (schema "extensions"). A
-- nonexistent schema in search_path is ignored, so this is safe on a stock
-- PostgreSQL where pgvector was installed into public. Both schemas are
-- platform-owned; neither is writable by the app roles.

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
    raise exception 'pgvector extension "vector" is not installed; apply 20261128120000 first';
  end if;

  -- The function pins its own search_path (below), so the resolved schema must
  -- be one of the two the literal list covers. Failing here is better than
  -- creating a function whose `<=>` resolves to nothing at call time.
  if v_schema not in ('public', 'extensions') then
    raise exception
      'pgvector is installed in schema "%", but match_document_chunks pins search_path to public, extensions; move the extension or edit this migration',
      v_schema;
  end if;

  perform set_config('search_path', format('public, %I, pg_temp', v_schema), false);
end;
$$;

-- ---------------------------------------------------------------------------
-- Identity accessor
-- ---------------------------------------------------------------------------
--
-- The app roles cannot call auth.uid(). On Supabase the auth schema is owned by
-- supabase_admin; `postgres` holds USAGE only and cannot grant it onward. A
-- PL/pgSQL body that names auth.uid() is compiled at first execution as the
-- calling role and fails with 42501 permission denied for schema auth.
--
-- This helper reads the same two settings directly and mirrors auth.uid()'s
-- coalesce order: current key first, legacy key second. An absent or empty
-- setting yields NULL; an invalid UUID still raises, so a malformed claim can
-- never be treated as an identity. security invoker matters: the claims are
-- session state of the caller, not of the function owner.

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

comment on function public.app_current_user_id() is
  'Current JWT subject from request.jwt.claim.sub or request.jwt.claims->>sub. Used instead of auth.uid() where USAGE on schema auth cannot be assumed.';

-- Functions are executable by PUBLIC by default, so the revoke is the control.
-- app_worker does not read claims through this helper; its policies still use
-- auth.uid(), which is resolved when the policy is created. Grant narrowly.
revoke all on function public.app_current_user_id() from public;
revoke all on function public.app_current_user_id() from anon;
revoke all on function public.app_current_user_id() from authenticated;
grant execute on function public.app_current_user_id() to app_user;

create function public.match_document_chunks(
  p_query_embedding vector(384),
  p_user_id uuid,
  p_document_ids uuid[] default null,
  p_match_count integer default null,
  p_min_similarity double precision default null
)
returns table (
  chunk_id uuid,
  document_id uuid,
  document_name text,
  chunk_index integer,
  content text,
  token_count integer,
  page_start integer,
  page_end integer,
  section text,
  similarity double precision,
  content_hash text
)
language plpgsql
stable
security invoker
set search_path = public, extensions, pg_temp
as $$
begin
  -- Defaults exist only for interactive use; a null at call time is an error,
  -- never a silent fallback to a wider result set.
  if p_query_embedding is null or p_user_id is null
     or p_match_count is null or p_min_similarity is null then
    raise exception 'p_query_embedding, p_user_id, p_match_count and p_min_similarity are required'
      using errcode = '22004';
  end if;

  if p_match_count < 1 or p_match_count > 20 then
    raise exception 'p_match_count must be between 1 and 20' using errcode = '22023';
  end if;

  if p_min_similarity < 0 or p_min_similarity > 1 then
    raise exception 'p_min_similarity must be between 0 and 1' using errcode = '22023';
  end if;

  if public.app_current_user_id() is distinct from p_user_id then
    raise exception 'p_user_id does not match the authenticated user' using errcode = '42501';
  end if;

  return query
  select
    c.id,
    c.document_id,
    d.filename,
    c.chunk_index,
    c.content,
    c.token_count,
    c.page_start,
    c.page_end,
    c.section,
    round(greatest(0, least(1, 1 - (c.embedding <=> p_query_embedding)))::numeric, 4)::double precision,
    c.content_hash
  from public.document_chunks c
  join public.documents d
    on d.id = c.document_id and d.user_id = c.user_id
  where c.user_id = p_user_id
    and d.user_id = p_user_id
    and d.status = 'ready'
    and (p_document_ids is null or c.document_id = any (p_document_ids))
    and (1 - (c.embedding <=> p_query_embedding)) >= p_min_similarity
  -- Filters run before LIMIT. Ordering uses raw cosine distance; ties after
  -- rounding are broken by document_id and chunk_index for determinism.
  order by c.embedding <=> p_query_embedding asc,
           c.document_id asc,
           c.chunk_index asc
  limit p_match_count;
end;
$$;

comment on function public.match_document_chunks(vector, uuid, uuid[], integer, double precision) is
  'Owner-scoped cosine retrieval over ready documents. Filters run before LIMIT; requires app_current_user_id() = p_user_id.';

-- Functions are executable by PUBLIC by default, so the revoke is the control.
revoke all on function public.match_document_chunks(
  vector, uuid, uuid[], integer, double precision) from public;
revoke all on function public.match_document_chunks(
  vector, uuid, uuid[], integer, double precision) from anon;
revoke all on function public.match_document_chunks(
  vector, uuid, uuid[], integer, double precision) from authenticated;

grant execute on function public.match_document_chunks(
  vector, uuid, uuid[], integer, double precision) to app_user;
