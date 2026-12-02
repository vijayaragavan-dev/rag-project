-- 20261128120200_functions_triggers.sql
--
-- Milestone 1 — Database Foundation.
-- Trigger functions for updated_at, the document state machine, and the
-- citation snapshot.
--
-- None of these functions is SECURITY DEFINER. They run with the invoking
-- role's privileges, so RLS still applies inside them. PostgreSQL grants
-- EXECUTE on new functions to PUBLIC by default; the grants migration must not
-- revoke that for these functions without re-granting to both app roles.

-- ---------------------------------------------------------------------------
-- updated_at
-- ---------------------------------------------------------------------------

create function public.set_updated_at()
returns trigger
language plpgsql
set search_path = pg_catalog
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- Document state machine
-- ---------------------------------------------------------------------------

create function public.enforce_document_status_transition()
returns trigger
language plpgsql
security invoker
set search_path = public, pg_temp
as $$
begin
  if tg_op = 'INSERT' then
    if new.status <> 'pending' then
      raise exception 'documents must be inserted as pending' using errcode = '23514';
    end if;
    return new;
  end if;

  if new.status = old.status then
    return new;
  end if;

  if old.status = 'pending' and new.status in ('processing','deleting') then
    return new;
  elsif old.status = 'processing' and new.status in ('ready','failed','deleting') then
    return new;
  elsif old.status = 'failed' and new.status in ('pending','deleting') then
    return new;
  elsif old.status = 'ready' and new.status = 'deleting' then
    return new;
  end if;

  raise exception 'invalid document status transition from % to %', old.status, new.status
    using errcode = '23514';
end;
$$;

-- ---------------------------------------------------------------------------
-- Citation snapshot: shape validation
-- ---------------------------------------------------------------------------

-- Validates the shape of messages.citations on insert and on update.
-- The API/Pydantic layer is the primary validator; this is defense in depth.
-- Keep it narrow: a bug here must not block a normal assistant-message insert.
create function public.validate_message_citations()
returns trigger
language plpgsql
security invoker
set search_path = public, pg_temp
as $$
declare
  v_allowed_keys constant text[] := array[
    'citation_id', 'document_id', 'chunk_id', 'chunk_index', 'document_name',
    'page_start', 'page_end', 'section', 'snippet', 'score', 'content_hash'
  ];
  v_count integer;
  v_i integer;
  v_elem jsonb;
  v_key text;
  v_seen text[] := array[]::text[];
begin
  if jsonb_typeof(new.citations) <> 'array' then
    raise exception 'citations must be a JSON array' using errcode = '23514';
  end if;

  v_count := jsonb_array_length(new.citations);
  if v_count > 20 then
    raise exception 'citations must contain at most 20 elements, got %', v_count
      using errcode = '23514';
  end if;

  for v_i in 0 .. v_count - 1 loop
    v_elem := new.citations -> v_i;

    if jsonb_typeof(v_elem) <> 'object' then
      raise exception 'citation % must be a JSON object', v_i using errcode = '23514';
    end if;

    if not (v_elem ?& v_allowed_keys) then
      raise exception 'citation % is missing one or more required keys', v_i
        using errcode = '23514';
    end if;

    for v_key in select jsonb_object_keys(v_elem) loop
      if not (v_key = any (v_allowed_keys)) then
        raise exception 'citation % has unknown key %', v_i, v_key using errcode = '23514';
      end if;
    end loop;

    if (v_elem ->> 'citation_id') !~ '^S[1-9][0-9]{0,2}$' then
      raise exception 'citation % citation_id must match S<n>', v_i using errcode = '23514';
    end if;
    if (v_elem ->> 'citation_id') = any (v_seen) then
      raise exception 'citation % repeats citation_id %', v_i, v_elem ->> 'citation_id'
        using errcode = '23514';
    end if;
    v_seen := v_seen || (v_elem ->> 'citation_id');

    if (v_elem ->> 'document_id')
       !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
      raise exception 'citation % document_id is not a lowercase UUID', v_i using errcode = '23514';
    end if;

    if (v_elem ->> 'chunk_id')
       !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' then
      raise exception 'citation % chunk_id is not a lowercase UUID', v_i using errcode = '23514';
    end if;

    if jsonb_typeof(v_elem -> 'chunk_index') <> 'number' then
      raise exception 'citation % chunk_index must be a number', v_i using errcode = '23514';
    end if;
    if (v_elem ->> 'chunk_index')::numeric < 0
       or (v_elem ->> 'chunk_index')::numeric <> trunc((v_elem ->> 'chunk_index')::numeric) then
      raise exception 'citation % chunk_index must be a non-negative integer', v_i
        using errcode = '23514';
    end if;

    if jsonb_typeof(v_elem -> 'document_name') <> 'string'
       or length(btrim(v_elem ->> 'document_name')) = 0 then
      raise exception 'citation % document_name must be a non-empty string', v_i
        using errcode = '23514';
    end if;

    if jsonb_typeof(v_elem -> 'page_start') = 'null'
       and jsonb_typeof(v_elem -> 'page_end') = 'null' then
      null;
    elsif jsonb_typeof(v_elem -> 'page_start') = 'number'
          and jsonb_typeof(v_elem -> 'page_end') = 'number' then
      if (v_elem ->> 'page_start')::numeric < 1
         or (v_elem ->> 'page_end')::numeric < (v_elem ->> 'page_start')::numeric
         or (v_elem ->> 'page_start')::numeric <> trunc((v_elem ->> 'page_start')::numeric)
         or (v_elem ->> 'page_end')::numeric <> trunc((v_elem ->> 'page_end')::numeric) then
        raise exception 'citation % page range must be 1-based integers with page_end >= page_start', v_i
          using errcode = '23514';
      end if;
    else
      raise exception 'citation % page_start and page_end must both be null or both be numbers', v_i
        using errcode = '23514';
    end if;

    if jsonb_typeof(v_elem -> 'section') <> 'null' then
      if jsonb_typeof(v_elem -> 'section') <> 'string'
         or length(btrim(v_elem ->> 'section')) = 0 then
        raise exception 'citation % section must be null or a non-empty string', v_i
          using errcode = '23514';
      end if;
    end if;

    if jsonb_typeof(v_elem -> 'snippet') <> 'string' then
      raise exception 'citation % snippet must be a string', v_i using errcode = '23514';
    end if;
    if length(v_elem ->> 'snippet') > 500 then
      raise exception 'citation % snippet exceeds 500 characters', v_i using errcode = '23514';
    end if;

    if jsonb_typeof(v_elem -> 'score') <> 'number' then
      raise exception 'citation % score must be a number', v_i using errcode = '23514';
    end if;
    if (v_elem ->> 'score')::numeric < 0 or (v_elem ->> 'score')::numeric > 1 then
      raise exception 'citation % score must be within [0,1]', v_i using errcode = '23514';
    end if;

    if (v_elem ->> 'content_hash') !~ '^[0-9a-f]{64}$' then
      raise exception 'citation % content_hash must be 64 lowercase hex characters', v_i
        using errcode = '23514';
    end if;
  end loop;

  -- Mirrors the table checks; kept here so a malformed citation fails with one
  -- consistent error rather than depending on constraint evaluation order.
  if new.answer_status = 'answered' and v_count = 0 then
    raise exception 'an answered message requires at least one citation' using errcode = '23514';
  end if;
  if new.answer_status in ('insufficient_evidence', 'blocked') and v_count <> 0 then
    raise exception 'answer_status % requires an empty citation array', new.answer_status
      using errcode = '23514';
  end if;

  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- Citation snapshot: immutability with one controlled exception
-- ---------------------------------------------------------------------------

-- Rejects every change to messages.citations except the deletion redaction:
-- same length and order, every field except snippet identical, each changed
-- snippet going from a non-redacted value to exactly '[source deleted]', and
-- the cited document owned by the message owner and currently 'deleting'.
--
-- The document lookup runs with the invoker's privileges, so RLS applies. A
-- redaction attempted by a role that cannot see the document fails closed.
create function public.enforce_citation_immutability()
returns trigger
language plpgsql
security invoker
set search_path = public, pg_temp
as $$
declare
  v_count integer;
  v_i integer;
  v_old jsonb;
  v_new jsonb;
begin
  if new.citations = old.citations then
    return new;
  end if;

  if jsonb_typeof(new.citations) <> 'array' or jsonb_typeof(old.citations) <> 'array' then
    raise exception 'citations must remain a JSON array' using errcode = '23514';
  end if;

  v_count := jsonb_array_length(old.citations);
  if jsonb_array_length(new.citations) <> v_count then
    raise exception 'citations are immutable: the number of citations cannot change'
      using errcode = '23514';
  end if;

  for v_i in 0 .. v_count - 1 loop
    v_old := old.citations -> v_i;
    v_new := new.citations -> v_i;

    if jsonb_typeof(v_old) <> 'object' or jsonb_typeof(v_new) <> 'object' then
      raise exception 'citation % must remain a JSON object', v_i using errcode = '23514';
    end if;

    if (v_new - 'snippet') is distinct from (v_old - 'snippet') then
      raise exception 'citations are immutable: only snippet may change (citation %)', v_i
        using errcode = '23514';
    end if;

    if (v_new ->> 'snippet') is distinct from (v_old ->> 'snippet') then
      if (v_new ->> 'snippet') is distinct from '[source deleted]'
         or (v_old ->> 'snippet') = '[source deleted]' then
        raise exception 'citation % snippet may only be redacted to [source deleted]', v_i
          using errcode = '23514';
      end if;

      if not exists (
        select 1
        from public.documents d
        where d.id = (v_new ->> 'document_id')::uuid
          and d.user_id = new.user_id
          and d.status = 'deleting'
      ) then
        raise exception 'citation % can only be redacted while its owned document is deleting', v_i
          using errcode = '23514';
      end if;
    end if;
  end loop;

  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------------------

create trigger documents_set_updated_at
  before update on public.documents
  for each row execute function public.set_updated_at();

create trigger conversations_set_updated_at
  before update on public.conversations
  for each row execute function public.set_updated_at();

create trigger documents_status_transition_insert
  before insert on public.documents
  for each row execute function public.enforce_document_status_transition();

create trigger documents_status_transition_update
  before update of status on public.documents
  for each row execute function public.enforce_document_status_transition();

-- Names are ordered deliberately: PostgreSQL fires same-event triggers in
-- alphabetical order, so shape validation runs before immutability. The
-- immutability function also guards element types, so the order is a safety
-- margin rather than the only defense.
create trigger messages_citations_1_validate
  before insert or update of citations on public.messages
  for each row execute function public.validate_message_citations();

create trigger messages_citations_2_immutable
  before update of citations on public.messages
  for each row execute function public.enforce_citation_immutability();
