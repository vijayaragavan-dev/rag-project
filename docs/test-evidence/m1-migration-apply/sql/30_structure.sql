-- Structural and invariant verification. Disposable database only.
\set ON_ERROR_STOP on
\pset pager off
set statement_timeout = '180s';

-- ------------------------------------------------------------ privileges ---
select public.test_assert(
  (select count(*) from information_schema.role_table_grants
   where grantee in ('anon','authenticated') and table_schema = 'public'
     and table_name in ('documents','document_chunks','conversations','messages')) = 0,
  'anon and authenticated hold no application table grants');

select public.test_assert(
  has_table_privilege('app_user','public.documents','SELECT,INSERT,DELETE')
  and not has_table_privilege('app_user','public.documents','UPDATE'),
  'app_user has table DML but only column-level UPDATE on documents');
select public.test_assert(
  has_column_privilege('app_user','public.documents','status','UPDATE')
  and has_column_privilege('app_user','public.documents','error_code','UPDATE')
  and not has_column_privilege('app_user','public.documents','storage_path','UPDATE')
  and not has_column_privilege('app_user','public.documents','filename','UPDATE')
  and not has_column_privilege('app_user','public.documents','mime_type','UPDATE')
  and not has_column_privilege('app_user','public.documents','user_id','UPDATE'),
  'app_user document UPDATE is limited to lifecycle columns');
select public.test_assert(
  has_column_privilege('app_user','public.messages','citations','UPDATE')
  and not has_column_privilege('app_user','public.messages','content','UPDATE')
  and not has_column_privilege('app_user','public.messages','role','UPDATE')
  and not has_table_privilege('app_user','public.messages','DELETE'),
  'app_user message UPDATE is limited to citations, with no DELETE');
select public.test_assert(
  not has_table_privilege('app_user','public.document_chunks','INSERT')
  and not has_table_privilege('app_user','public.document_chunks','DELETE'),
  'app_user cannot write chunks');
select public.test_assert(
  has_table_privilege('app_worker','public.document_chunks','SELECT,INSERT,DELETE')
  and has_column_privilege('app_worker','public.documents','ingestion_attempts','UPDATE')
  and has_column_privilege('app_worker','public.documents','updated_at','UPDATE')
  and not has_column_privilege('app_worker','public.documents','storage_path','UPDATE')
  and not has_table_privilege('app_worker','public.conversations','SELECT')
  and not has_table_privilege('app_worker','public.messages','SELECT'),
  'app_worker has chunk DML and lifecycle columns, and no conversation/message access');

select public.test_assert(
  has_function_privilege('app_user',
    'public.match_document_chunks(vector,uuid,uuid[],integer,double precision)','EXECUTE')
  and not has_function_privilege('app_worker',
    'public.match_document_chunks(vector,uuid,uuid[],integer,double precision)','EXECUTE')
  and not has_function_privilege('anon',
    'public.match_document_chunks(vector,uuid,uuid[],integer,double precision)','EXECUTE')
  and not has_function_privilege('authenticated',
    'public.match_document_chunks(vector,uuid,uuid[],integer,double precision)','EXECUTE'),
  'retrieval execute is granted to app_user only');

select public.test_assert(
  (select not prosecdef and provolatile = 's'
   from pg_proc where oid = 'public.match_document_chunks(vector,uuid,uuid[],integer,double precision)'::regprocedure),
  'retrieval function is SECURITY INVOKER and STABLE');
select public.test_assert(
  (select pg_get_functiondef(oid) like '%extensions%'
   from pg_proc where oid = 'public.match_document_chunks(vector,uuid,uuid[],integer,double precision)'::regprocedure),
  'retrieval function pins the extension schema in its search_path');
select public.test_assert(
  (select count(*) from pg_proc
   where proname in ('set_updated_at','enforce_document_status_transition',
                     'validate_message_citations','enforce_citation_immutability')
     and prosecdef) = 0,
  'no trigger function is SECURITY DEFINER');

-- ------------------------------------------------------ identity accessor ---
select public.test_assert(
  (select l.lanname = 'sql'
          and p.provolatile = 's'
          and not p.prosecdef
          and p.prorettype = 'uuid'::regtype
          and p.proconfig @> array['search_path=public, pg_temp']
          and p.proowner not in (
            select oid from pg_roles where rolname in ('app_user','app_worker'))
   from pg_proc p
   join pg_language l on l.oid = p.prolang
   where p.oid = 'public.app_current_user_id()'::regprocedure),
  'identity accessor is SQL, STABLE, SECURITY INVOKER, owner-run, pinned search_path');

select public.test_assert(
  has_function_privilege('app_user', 'public.app_current_user_id()', 'EXECUTE')
  and not has_function_privilege('app_worker', 'public.app_current_user_id()', 'EXECUTE')
  and not has_function_privilege('anon', 'public.app_current_user_id()', 'EXECUTE')
  and not has_function_privilege('authenticated', 'public.app_current_user_id()', 'EXECUTE')
  and (select p.proacl is not null
              and not exists (
                select 1 from aclexplode(p.proacl) a
                where a.grantee = 0 and a.privilege_type = 'EXECUTE')
       from pg_proc p
       where p.oid = 'public.app_current_user_id()'::regprocedure),
  'identity accessor execute is granted to app_user only, not PUBLIC');

select public.test_assert(
  (select pg_get_functiondef(oid) like '%app_current_user_id()%'
          and pg_get_functiondef(oid) not like '%auth.uid()%'
   from pg_proc
   where oid = 'public.match_document_chunks(vector,uuid,uuid[],integer,double precision)'::regprocedure),
  'retrieval calls the public accessor, not auth.uid()');

select public.test_assert(
  not has_schema_privilege('app_user', 'auth', 'usage')
  and not has_schema_privilege('app_worker', 'auth', 'usage'),
  'app roles hold no USAGE on schema auth');

-- ---------------------------------------------------------------- policies --
select public.test_assert(
  (select count(*) from pg_policies where schemaname='public' and tablename='documents') = 10
  and (select count(*) from pg_policies where schemaname='public' and tablename='document_chunks') = 2
  and (select count(*) from pg_policies where schemaname='public' and tablename='conversations') = 1
  and (select count(*) from pg_policies where schemaname='public' and tablename='messages') = 3,
  'expected policy count per table');
select public.test_assert(
  (select count(*) from pg_policies
   where schemaname='public' and tablename in ('documents','document_chunks','conversations','messages')
     and (qual = 'true' or with_check = 'true')) = 0,
  'no application policy uses USING (true) or WITH CHECK (true)');
select public.test_assert(
  (select bool_and(relrowsecurity and relforcerowsecurity) from pg_class
   where oid in ('public.documents'::regclass,'public.document_chunks'::regclass,
                 'public.conversations'::regclass,'public.messages'::regclass)),
  'RLS is enabled and forced on all four tables');

-- ----------------------------------------------------------------- indexes --
select public.test_assert(
  (select indexdef from pg_indexes where schemaname='public'
     and indexname='document_chunks_embedding_hnsw') like '%vector_cosine_ops%',
  'HNSW index uses vector_cosine_ops');
select public.test_assert(
  (select indexdef from pg_indexes where schemaname='public'
     and indexname='documents_user_content_hash_active_key') like '%deleting%',
  'duplicate index is partial on status <> deleting');
select public.test_assert(
  (select count(*) from pg_indexes where schemaname='public'
     and indexname in ('documents_user_created_idx','documents_pending_created_idx',
                       'documents_processing_started_idx','documents_deleting_updated_idx',
                       'document_chunks_user_document_idx','conversations_user_updated_idx',
                       'messages_conversation_created_idx')) = 7,
  'all query-support indexes exist');

-- --------------------------------------------------------- default grants ---
create table public.zz_default_probe (id integer);
select public.test_assert(
  not has_table_privilege('anon','public.zz_default_probe','SELECT')
  and not has_table_privilege('authenticated','public.zz_default_probe','SELECT'),
  'default privileges grant client roles nothing on new tables');
drop table public.zz_default_probe;

-- ---------------------------------------------------------------- storage ---
select public.test_assert(
  exists (select 1 from storage.buckets where id = 'documents' and public = false),
  'private documents bucket exists');
select public.test_assert(
  exists (select 1 from pg_policies where schemaname='storage' and tablename='objects'
          and policyname='documents_storage_owner_select' and cmd='SELECT'),
  'storage read policy exists');
select public.test_assert(
  (select count(*) from pg_policies where schemaname='storage' and tablename='objects'
   and cmd in ('INSERT','UPDATE','DELETE')) = 0,
  'no client write policy on storage objects');

-- ----------------------------------------------------- error-state invariant
insert into public.documents
  (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
values
  ('33333333-3333-4333-8333-333333333333','11111111-1111-4111-8111-111111111111',
   'd.pdf','application/pdf',10,
   '11111111-1111-4111-8111-111111111111/33333333-3333-4333-8333-333333333333/x.pdf',
   repeat('3',64));
update public.documents set status='processing', processing_started_at=clock_timestamp()
where id='33333333-3333-4333-8333-333333333333';
update public.documents set status='failed', error_code='parse_error', error_message='bad pdf'
where id='33333333-3333-4333-8333-333333333333';
select public.test_expect_sqlstate(
  $q$update public.documents set status='deleting'
     where id='33333333-3333-4333-8333-333333333333'$q$,
  '23514', 'moving a failed document to deleting without clearing errors is rejected');
update public.documents set status='deleting', error_code=null, error_message=null
where id='33333333-3333-4333-8333-333333333333';
select public.test_assert(
  (select status from public.documents where id='33333333-3333-4333-8333-333333333333')='deleting',
  'clearing the error fields allows the deleting transition');

insert into public.documents
  (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
values
  ('44444444-4444-4444-8444-444444444444','11111111-1111-4111-8111-111111111111',
   'e.pdf','application/pdf',10,
   '11111111-1111-4111-8111-111111111111/44444444-4444-4444-8444-444444444444/x.pdf',
   repeat('4',64));
update public.documents set status='processing', processing_started_at=clock_timestamp()
where id='44444444-4444-4444-8444-444444444444';
select public.test_expect_sqlstate(
  $q$update public.documents set status='ready', ingested_at=clock_timestamp(), chunk_count=0
     where id='44444444-4444-4444-8444-444444444444'$q$,
  '23514', 'ready without chunks is rejected');
update public.documents set status='ready', ingested_at=clock_timestamp(), chunk_count=1
where id='44444444-4444-4444-8444-444444444444';
select public.test_assert(
  (select status from public.documents where id='44444444-4444-4444-8444-444444444444')='ready',
  'ready with chunks is accepted');

select public.test_expect_sqlstate(
  $q$insert into public.documents
       (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash,status)
     values ('66666666-6666-4666-8666-666666666666',
             '11111111-1111-4111-8111-111111111111','f.pdf',
             'application/pdf',10,
             '11111111-1111-4111-8111-111111111111/66666666-6666-4666-8666-666666666666/x.pdf',
             repeat('6',64),'ready')$q$,
  '23514', 'a document cannot be inserted outside pending');

select public.test_expect_sqlstate(
  $q$insert into public.documents
       (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
     values ('77777777-7777-4777-8777-777777777777',
             '11111111-1111-4111-8111-111111111111','../evil.pdf',
             'application/pdf',10,
             '11111111-1111-4111-8111-111111111111/77777777-7777-4777-8777-777777777777/x.pdf',
             repeat('7',64))$q$,
  '23514', 'a filename containing path separators is rejected');

select public.test_expect_sqlstate(
  $q$insert into public.documents
       (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
     values ('88888888-8888-4888-8888-888888888888',
             '11111111-1111-4111-8111-111111111111','h.exe',
             'application/x-msdownload',10,
             '11111111-1111-4111-8111-111111111111/88888888-8888-4888-8888-888888888888/x.exe',
             repeat('8',64))$q$,
  '23514', 'a non-allowlisted MIME type is rejected');

select public.test_expect_sqlstate(
  $q$insert into public.documents
       (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
     values ('99999999-9999-4999-8999-999999999999',
             '11111111-1111-4111-8111-111111111111','dup.pdf',
             'application/pdf',10,
             '11111111-1111-4111-8111-111111111111/99999999-9999-4999-8999-999999999999/x.pdf',
             repeat('f',64))$q$,
  '23505', 'a duplicate (user_id, content_hash) is rejected');

-- ------------------------------------------------------------ token checks --
select public.test_expect_sqlstate(
  $q$insert into public.messages (conversation_id,user_id,role,content,citations,answer_status,
                                  input_tokens,output_tokens,total_tokens)
     values ('cccccccc-cccc-4ccc-8ccc-cccccccccccc',
             '11111111-1111-4111-8111-111111111111','assistant','a','[]','insufficient_evidence',
             10,5,99)$q$,
  '23514', 'total_tokens must equal input + output');

select public.test_expect_sqlstate(
  format($q$insert into public.messages (conversation_id,user_id,role,content,citations,answer_status)
            values ('cccccccc-cccc-4ccc-8ccc-cccccccccccc',
                    '11111111-1111-4111-8111-111111111111','assistant','a',
                    (select jsonb_agg(public.test_citations(%L::uuid,%L::uuid,'s') -> 0
                                      || jsonb_build_object('citation_id','S' || g))
                     from generate_series(1,21) g), 'answered')$q$,
         'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
         'c0000000-0000-4000-8000-000000000001'),
  '23514', 'more than 20 citations is rejected');

-- ----------------------------------------------------------- query plan ----
insert into public.documents
  (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
values
  ('55555555-5555-4555-8555-555555555555','11111111-1111-4111-8111-111111111111',
   'big.pdf','application/pdf',100,
   '11111111-1111-4111-8111-111111111111/55555555-5555-4555-8555-555555555555/x.pdf',
   repeat('5',64));
update public.documents set status='processing', processing_started_at=clock_timestamp()
where id='55555555-5555-4555-8555-555555555555';
update public.documents set status='ready', ingested_at=clock_timestamp(), chunk_count=3000
where id='55555555-5555-4555-8555-555555555555';

insert into public.document_chunks
  (document_id,user_id,chunk_index,content,token_count,content_hash,
   embedding_model,embedding_revision,embedding)
select '55555555-5555-4555-8555-555555555555'::uuid,
       '11111111-1111-4111-8111-111111111111'::uuid,
       g, 'chunk ' || g, 10, repeat('5',64), 'm', 'r',
       (select array_agg(random()::real)::vector from generate_series(1,384))
from generate_series(0,2999) g;

analyze public.document_chunks;
analyze public.documents;

select public.test_assert(
  (select count(*) from public.document_chunks
   where document_id='55555555-5555-4555-8555-555555555555') = 3000,
  'seeded 3000 chunks for the plan check');
