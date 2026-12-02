-- Behavioural verification for the Milestone 1 migrations.
-- Disposable database only. Not part of the project.
\set ON_ERROR_STOP on
\pset pager off

-- ---------------------------------------------------------------- helpers ---
create or replace function public.test_assert(p_ok boolean, p_label text)
returns void language plpgsql as $$
begin
  if p_ok is not true then
    raise exception 'FAIL: %', p_label;
  end if;
  raise notice 'ok: %', p_label;
end $$;

create or replace function public.test_expect_sqlstate(p_sql text, p_state text, p_label text)
returns void language plpgsql as $$
begin
  begin
    execute p_sql;
  exception when others then
    if sqlstate <> p_state then
      raise exception 'FAIL %: expected sqlstate %, got % (%)', p_label, p_state, sqlstate, sqlerrm;
    end if;
    raise notice 'ok: % (sqlstate %)', p_label, sqlstate;
    return;
  end;
  raise exception 'FAIL %: expected sqlstate %, statement succeeded', p_label, p_state;
end $$;

create or replace function public.test_vec(p_pos integer)
returns vector language sql immutable as $$
  select (('[' || repeat('0,', p_pos - 1) || '1' || repeat(',0', 384 - p_pos) || ']'))::vector
$$;

create or replace function public.test_citations(
  p_doc uuid, p_chunk uuid, p_snippet text, p_score numeric default 0.8)
returns jsonb language sql immutable as $$
  select jsonb_build_array(jsonb_build_object(
    'citation_id', 'S1',
    'document_id', p_doc::text,
    'chunk_id', p_chunk::text,
    'chunk_index', 0,
    'document_name', 'a.pdf',
    'page_start', 1,
    'page_end', 1,
    'section', null,
    'snippet', p_snippet,
    'score', p_score,
    'content_hash', repeat('b', 64)
  ))
$$;

-- ------------------------------------------------------------------ setup ---
insert into auth.users (id) values
  ('11111111-1111-4111-8111-111111111111'),
  ('22222222-2222-4222-8222-222222222222')
on conflict do nothing;

insert into public.documents
  (id, user_id, filename, mime_type, size_bytes, storage_path, content_hash)
values
  ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
   '11111111-1111-4111-8111-111111111111', 'a.pdf', 'application/pdf', 10,
   '11111111-1111-4111-8111-111111111111/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/00000000-0000-4000-8000-000000000001.pdf',
   repeat('a', 64))
on conflict do nothing;

-- ============================================= identity accessor ===========
-- Direct semantics, as the migration owner. Claims are transaction-local so
-- nothing leaks into the role-switching sections below.
begin;
select set_config('request.jwt.claims', '', true);
select set_config('request.jwt.claim.sub', '', true);
select public.test_assert(
  public.app_current_user_id() is null,
  'accessor returns null when both claims are empty');

select set_config('request.jwt.claim.sub',
  '11111111-1111-4111-8111-111111111111', true);
select public.test_assert(
  public.app_current_user_id() = '11111111-1111-4111-8111-111111111111'::uuid,
  'accessor reads request.jwt.claim.sub');

select set_config('request.jwt.claim.sub', '', true);
select set_config('request.jwt.claims',
  '{"sub":"22222222-2222-4222-8222-222222222222","role":"authenticated"}', true);
select public.test_assert(
  public.app_current_user_id() = '22222222-2222-4222-8222-222222222222'::uuid,
  'accessor falls back to request.jwt.claims->>sub');

select set_config('request.jwt.claim.sub',
  '11111111-1111-4111-8111-111111111111', true);
select public.test_assert(
  public.app_current_user_id() = '11111111-1111-4111-8111-111111111111'::uuid,
  'legacy claim wins when both keys are set');

select set_config('request.jwt.claim.sub', '', true);
select set_config('request.jwt.claims', '{"role":"authenticated"}', true);
select public.test_assert(
  public.app_current_user_id() is null,
  'accessor returns null when claims carry no sub');

select set_config('request.jwt.claims', '{"sub":"not-a-uuid"}', true);
select public.test_expect_sqlstate(
  'select public.app_current_user_id()', '22P02',
  'accessor rejects a malformed UUID in the JSON claim');

select set_config('request.jwt.claim.sub', 'not-a-uuid', true);
select set_config('request.jwt.claims', '', true);
select public.test_expect_sqlstate(
  'select public.app_current_user_id()', '22P02',
  'accessor rejects a malformed UUID in the legacy claim');
commit;

-- =========================================================== worker: claim ==
begin;
set local role app_worker;
select public.test_assert(current_user = 'app_worker', 'session runs as app_worker');

select public.test_assert(
  (select count(*) from public.documents where user_id = '22222222-2222-4222-8222-222222222222') = 0,
  'worker cannot see a document that does not exist yet');

-- The worker does not retrieve: no EXECUTE on the function, and no read path
-- through RLS once owner claims are absent.
select public.test_expect_sqlstate(
  $q$select * from public.match_document_chunks(
       public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 0.0)$q$,
  '42501', 'worker cannot execute the retrieval function');

with candidate as (
  select id from public.documents
  where status = 'pending' and ingestion_attempts < 3
  order by created_at
  for update skip locked
  limit 1
)
update public.documents d
set status = 'processing',
    processing_started_at = clock_timestamp(),
    ingestion_attempts = d.ingestion_attempts + 1,
    error_code = null,
    error_message = null
from candidate c
where d.id = c.id and d.status = 'pending' and d.ingestion_attempts < 3;

select public.test_assert(
  (select status from public.documents where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa') = 'processing',
  'worker claim moved pending -> processing');
select public.test_assert(
  (select ingestion_attempts from public.documents where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa') = 1,
  'worker claim incremented ingestion_attempts to 1');

-- No owner claims: chunk work must be invisible and unwritable.
select public.test_assert(
  (select count(*) from public.document_chunks) = 0,
  'worker without owner claims sees no chunks');
select public.test_expect_sqlstate(
  $q$insert into public.document_chunks
       (document_id, user_id, chunk_index, content, token_count, content_hash,
        embedding_model, embedding_revision, embedding)
     values ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
             '11111111-1111-4111-8111-111111111111', 0, 'x', 5, repeat('a',64),
             'm', 'r', public.test_vec(1))$q$,
  '42501', 'worker without owner claims cannot insert a chunk');
commit;

-- ======================================================== worker: finalize ==
begin;
set local role app_worker;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);

insert into public.document_chunks
  (id, document_id, user_id, chunk_index, content, token_count, content_hash,
   embedding_model, embedding_revision, embedding)
values
  ('c0000000-0000-4000-8000-000000000001', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
   '11111111-1111-4111-8111-111111111111', 0, 'alpha chunk', 3, repeat('a', 64),
   'sentence-transformers/all-MiniLM-L6-v2', 'rev', public.test_vec(1)),
  ('c0000000-0000-4000-8000-000000000002', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
   '11111111-1111-4111-8111-111111111111', 1, 'beta chunk', 3, repeat('b', 64),
   'sentence-transformers/all-MiniLM-L6-v2', 'rev', public.test_vec(2));
select public.test_assert(
  (select count(*) from public.document_chunks
   where document_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa') = 2,
  'worker with owner claims inserted two chunks');

-- Wrong fence must not finalize.
do $$
declare n integer;
begin
  update public.documents
  set status = 'ready', chunk_count = 2, ingested_at = clock_timestamp()
  where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
    and user_id = '11111111-1111-4111-8111-111111111111'
    and status = 'processing'
    and ingestion_attempts = 2;
  get diagnostics n = row_count;
  perform public.test_assert(n = 0, 'stale fence (attempts=2) finalizes zero rows');
end $$;

update public.documents
set status = 'ready', chunk_count = 2, ingested_at = clock_timestamp()
where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
  and user_id = '11111111-1111-4111-8111-111111111111'
  and status = 'processing'
  and ingestion_attempts = 1;
select public.test_assert(
  (select status from public.documents where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa') = 'ready',
  'matching fence finalizes to ready');
commit;

-- ============================== no USAGE on schema auth ==================
-- Reproduces the Supabase condition: app_user holds no USAGE on auth. The
-- migrations do not grant it, so the revoke is belt-and-braces; it is rolled
-- back so the rest of the suite runs under the same state either way.
create or replace function public.test_identity_wrapper()
returns uuid
language plpgsql
stable
security invoker
set search_path = public, pg_temp
as $$
begin
  return public.app_current_user_id();
end;
$$;

begin;
revoke usage on schema auth from app_user;
select public.test_assert(
  not has_schema_privilege('app_user', 'auth', 'usage'),
  'app_user holds no USAGE on schema auth');

set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);
select public.test_assert(
  public.app_current_user_id() = '11111111-1111-4111-8111-111111111111'::uuid,
  'accessor executes without USAGE on schema auth');
select public.test_assert(
  (select count(*) from public.documents) = 1,
  'RLS policy evaluation works without USAGE on schema auth');
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 0.0)) = 2,
  'retrieval executes without USAGE on schema auth');
select public.test_assert(
  public.test_identity_wrapper() = '11111111-1111-4111-8111-111111111111'::uuid,
  'a PL/pgSQL wrapper can call the accessor without USAGE on schema auth');
rollback;

drop function public.test_identity_wrapper();

-- ============================== unready documents are excluded ===========
-- A pending document with a chunk of its own: readiness, not the presence of
-- vectors, decides what retrieval may return.
begin;
insert into public.documents
  (id, user_id, filename, mime_type, size_bytes, storage_path, content_hash)
values
  ('12121212-1212-4212-8212-121212121212',
   '11111111-1111-4111-8111-111111111111', 'pending.pdf', 'application/pdf', 10,
   '11111111-1111-4111-8111-111111111111/12121212-1212-4212-8212-121212121212/00000000-0000-4000-8000-000000000004.pdf',
   repeat('9', 64));
insert into public.document_chunks
  (document_id, user_id, chunk_index, content, token_count, content_hash,
   embedding_model, embedding_revision, embedding)
values
  ('12121212-1212-4212-8212-121212121212',
   '11111111-1111-4111-8111-111111111111', 0, 'pending chunk', 3, repeat('9', 64),
   'sentence-transformers/all-MiniLM-L6-v2', 'rev', public.test_vec(1));

set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 0.0)) = 2,
  'a pending document''s chunk is excluded from retrieval');
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111',
     array['12121212-1212-4212-8212-121212121212']::uuid[], 8, 0.0)) = 0,
  'the document filter cannot surface an unready document');
rollback;

-- ==================================================== app_user: retrieval ===
begin;
set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);
select public.test_assert(current_user = 'app_user', 'session runs as app_user');

select public.test_assert(
  (select count(*) from public.documents) = 1,
  'owner sees exactly one document');
select public.test_assert(
  (select count(*) from public.document_chunks) = 2,
  'owner sees two chunks');
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 0.0)) = 2,
  'retrieval returns both ready chunks above threshold 0');
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 0.9)) = 1,
  'threshold 0.9 keeps only the nearest chunk');
select public.test_assert(
  (select similarity from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 1, 0.0)) = 1.0,
  'nearest chunk scores 1.0');
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111',
     array['aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa']::uuid[], 8, 0.0)) = 2,
  'document filter accepts the owned document');
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111',
     array['bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb']::uuid[], 8, 0.0)) = 0,
  'document filter on a foreign id yields zero rows');
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 1, 0.0)) = 1,
  'retrieval honors a top-k of 1');

select public.test_expect_sqlstate(
  $q$select * from public.match_document_chunks(
       public.test_vec(1), '22222222-2222-4222-8222-222222222222', null, 8, 0.0)$q$,
  '42501', 'retrieval with a mismatched p_user_id fails closed');
select public.test_expect_sqlstate(
  $q$select * from public.match_document_chunks(
       public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, null, 0.0)$q$,
  '22004', 'retrieval with a null match_count raises 22004');
select public.test_expect_sqlstate(
  $q$select * from public.match_document_chunks(
       public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 1.5)$q$,
  '22023', 'retrieval with an out-of-range threshold raises 22023');

-- ======================================================= app_user: grants ===
select public.test_expect_sqlstate(
  $q$update public.documents set storage_path = 'x' where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'$q$,
  '42501', 'request role cannot rewrite storage_path');
select public.test_expect_sqlstate(
  $q$update public.documents set content_hash = repeat('f',64) where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'$q$,
  '42501', 'request role cannot rewrite content_hash');

-- A fresh pending document, inserted by the request role, isolates the RLS
-- WITH CHECK from the state-machine trigger (which would otherwise reject
-- ready -> processing with 23514 before RLS is evaluated).
insert into public.documents
  (id, user_id, filename, mime_type, size_bytes, storage_path, content_hash)
values
  ('ffffffff-ffff-4fff-8fff-ffffffffffff',
   '11111111-1111-4111-8111-111111111111', 'c.pdf', 'application/pdf', 10,
   '11111111-1111-4111-8111-111111111111/ffffffff-ffff-4fff-8fff-ffffffffffff/00000000-0000-4000-8000-000000000003.pdf',
   repeat('f', 64));
select public.test_assert(
  (select status from public.documents where id = 'ffffffff-ffff-4fff-8fff-ffffffffffff') = 'pending',
  'request role inserts its own document as pending');
select public.test_expect_sqlstate(
  $q$update public.documents set status = 'processing' where id = 'ffffffff-ffff-4fff-8fff-ffffffffffff'$q$,
  '42501', 'request role cannot move a pending document to processing');
select public.test_expect_sqlstate(
  $q$insert into public.document_chunks
       (document_id, user_id, chunk_index, content, token_count, content_hash,
        embedding_model, embedding_revision, embedding)
     values ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
             '11111111-1111-4111-8111-111111111111', 9, 'x', 5, repeat('a',64),
             'm', 'r', public.test_vec(1))$q$,
  '42501', 'request role cannot insert a chunk');

-- ==================================================== app_user: citations ===
insert into public.conversations (id, user_id, title)
values ('cccccccc-cccc-4ccc-8ccc-cccccccccccc',
        '11111111-1111-4111-8111-111111111111', 'first question');

insert into public.messages
  (id, conversation_id, user_id, role, content, citations, answer_status,
   model, input_tokens, output_tokens, total_tokens)
values
  ('dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
   '11111111-1111-4111-8111-111111111111', 'assistant', 'answer',
   public.test_citations('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
                         'c0000000-0000-4000-8000-000000000001', 'snippet'),
   'answered', 'gemini-3.8-flash', 10, 5, 15);
select public.test_assert(
  (select jsonb_array_length(citations) from public.messages
   where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd') = 1,
  'valid assistant message with one citation inserts');

select public.test_expect_sqlstate(
  format($q$insert into public.messages (conversation_id,user_id,role,content,citations,answer_status)
            values ('cccccccc-cccc-4ccc-8ccc-cccccccccccc',
                    '11111111-1111-4111-8111-111111111111','assistant','a',
                    public.test_citations(%L::uuid, %L::uuid, 's', 1.5), 'answered')$q$,
         'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
         'c0000000-0000-4000-8000-000000000001'),
  '23514', 'citation score above 1 is rejected');
select public.test_expect_sqlstate(
  format($q$insert into public.messages (conversation_id,user_id,role,content,citations,answer_status)
            values ('cccccccc-cccc-4ccc-8ccc-cccccccccccc',
                    '11111111-1111-4111-8111-111111111111','assistant','a',
                    jsonb_build_array(public.test_citations(%L::uuid, %L::uuid, 's') -> 0
                                      || '{"unexpected":"x"}'), 'answered')$q$,
         'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
         'c0000000-0000-4000-8000-000000000001'),
  '23514', 'citation with an unknown key is rejected');
select public.test_expect_sqlstate(
  $q$insert into public.messages (conversation_id,user_id,role,content,citations)
     values ('cccccccc-cccc-4ccc-8ccc-cccccccccccc',
             '11111111-1111-4111-8111-111111111111','user','q',
             public.test_citations('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
                                   'c0000000-0000-4000-8000-000000000001','s'))$q$,
  '23514', 'user message cannot carry citations');
select public.test_expect_sqlstate(
  format($q$update public.messages set citations = public.test_citations(%L::uuid, %L::uuid, 's', 0.9)
            where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd'$q$,
         'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
         'c0000000-0000-4000-8000-000000000001'),
  '23514', 'citation score cannot change after insert');
select public.test_expect_sqlstate(
  format($q$update public.messages set content = 'rewritten'
            where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd'$q$),
  '42501', 'request role cannot rewrite message content');
commit;

-- ================================================= app_user: cross-user ====
begin;
set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"22222222-2222-4222-8222-222222222222","role":"authenticated"}', true);
select public.test_assert(
  (select count(*) from public.documents) = 0,
  'second user sees none of the first user''s documents');
select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '22222222-2222-4222-8222-222222222222', null, 8, 0.0)) = 0,
  'second user retrieves none of the first user''s chunks');
select public.test_assert(
  (select count(*) from public.messages) = 0,
  'second user sees none of the first user''s messages');
do $$
declare n integer;
begin
  update public.messages set citations = '[]'::jsonb
  where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd';
  get diagnostics n = row_count;
  perform public.test_assert(n = 0, 'second user cannot update the first user''s message');
end $$;
select public.test_expect_sqlstate(
  $q$insert into public.documents (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
     values ('eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
             '11111111-1111-4111-8111-111111111111','b.pdf','application/pdf',10,
             '11111111-1111-4111-8111-111111111111/eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee/00000000-0000-4000-8000-000000000002.pdf',
             repeat('e',64))$q$,
  '42501', 'second user cannot insert a document owned by the first');
commit;

-- ==================================================== app_user: deletion ===
begin;
set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);
do $$
declare n integer;
begin
  delete from public.documents where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
  get diagnostics n = row_count;
  perform public.test_assert(n = 0, 'ready document cannot be deleted before it is deleting');
end $$;

update public.documents
set status = 'deleting', error_code = null, error_message = null
where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
select public.test_assert(
  (select status from public.documents where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa') = 'deleting',
  'owner moves the document to deleting');

select public.test_assert(
  (select count(*) from public.match_document_chunks(
     public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 0.0)) = 0,
  'a deleting document is no longer retrievable');

update public.messages
set citations = public.test_citations('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
                                      'c0000000-0000-4000-8000-000000000001',
                                      '[source deleted]')
where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd';
select public.test_assert(
  (select citations -> 0 ->> 'snippet' from public.messages
   where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd') = '[source deleted]',
  'citation snippet is redacted while the document is deleting');
select public.test_assert(
  (select (citations -> 0 ->> 'score')::numeric from public.messages
   where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd') = 0.8,
  'redaction leaves every other citation field intact');

select public.test_expect_sqlstate(
  format($q$update public.messages
            set citations = public.test_citations(%L::uuid, %L::uuid, 'second redaction')
            where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd'$q$,
         'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
         'c0000000-0000-4000-8000-000000000001'),
  '23514', 'a redacted snippet cannot be rewritten to anything else');

delete from public.documents where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa';
select public.test_assert(
  (select count(*) from public.documents where id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa') = 0,
  'deleting document row is removed');
commit;

select public.test_assert(
  (select count(*) from public.document_chunks
   where document_id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa') = 0,
  'chunks cascaded with the deleted document');
select public.test_assert(
  (select count(*) from public.messages
   where id = 'dddddddd-dddd-4ddd-8ddd-dddddddddddd') = 1,
  'the citation snapshot survives source deletion');
