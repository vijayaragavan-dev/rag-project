-- Storage-path probe and query-plan measurement. Disposable database only.
\set ON_ERROR_STOP on
\pset pager off

select public.test_expect_sqlstate(
  $q$insert into public.documents
       (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
     values ('abababab-abab-4bab-8bab-abababababab',
             '11111111-1111-4111-8111-111111111111','ok.pdf',
             'application/pdf',10,'wrong/prefix/x.pdf',repeat('c',64))$q$,
  '23514', 'a storage_path outside the user/document prefix is rejected');

select public.test_expect_sqlstate(
  $q$insert into public.documents
       (id,user_id,filename,mime_type,size_bytes,storage_path,content_hash)
     values ('acacacac-acac-4cac-8cac-acacacacacac',
             '11111111-1111-4111-8111-111111111111','ok.pdf',
             'application/pdf',10,
             '11111111-1111-4111-8111-111111111111/../acacacac-acac-4cac-8cac-acacacacacac/x.pdf',
             repeat('d',64))$q$,
  '23514', 'a storage_path containing .. is rejected');

\echo '=== plan A: match_document_chunks as app_user (default settings) ==='
begin;
set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);
explain (analyze, buffers, costs off)
select * from public.match_document_chunks(
  public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 0.0);
commit;

\echo '=== plan B: same function with seq scans disabled ==='
begin;
set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);
set local enable_seqscan = off;
explain (analyze, buffers, costs off)
select * from public.match_document_chunks(
  public.test_vec(1), '11111111-1111-4111-8111-111111111111', null, 8, 0.0);
commit;

\echo '=== plan C: equivalent query without the tie-breakers, seq scans disabled ==='
begin;
set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);
set local enable_seqscan = off;
explain (analyze, buffers, costs off)
select c.id
from public.document_chunks c
join public.documents d on d.id = c.document_id and d.user_id = c.user_id
where c.user_id = '11111111-1111-4111-8111-111111111111'
  and d.user_id = '11111111-1111-4111-8111-111111111111'
  and d.status = 'ready'
  and (1 - (c.embedding <=> public.test_vec(1))) >= 0.0
order by c.embedding <=> public.test_vec(1) asc
limit 8;
commit;

\echo '=== plan D: same query WITH the tie-breakers, seq scans disabled ==='
begin;
set local role app_user;
select set_config('request.jwt.claims',
  '{"sub":"11111111-1111-4111-8111-111111111111","role":"authenticated"}', true);
set local enable_seqscan = off;
explain (analyze, buffers, costs off)
select c.id
from public.document_chunks c
join public.documents d on d.id = c.document_id and d.user_id = c.user_id
where c.user_id = '11111111-1111-4111-8111-111111111111'
  and d.user_id = '11111111-1111-4111-8111-111111111111'
  and d.status = 'ready'
  and (1 - (c.embedding <=> public.test_vec(1))) >= 0.0
order by c.embedding <=> public.test_vec(1) asc, c.document_id asc, c.chunk_index asc
limit 8;
commit;
