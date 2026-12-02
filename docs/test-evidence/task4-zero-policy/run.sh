#!/usr/bin/env bash
# Task 4 evidence harness. Runs INSIDE a disposable pgvector/pgvector:pg17
# container with /repo read-only and /out writable. Never contacts Supabase.
set -u
export LC_ALL=C
MIG=/repo/supabase/migrations
STUB=/repo/docs/test-evidence/m1-migration-apply/sql/00_stubs.sql
OUT=/out/task4.log
DB=task4
: > "$OUT"

q() { psql -U postgres -X -q -At -d "$DB" "$@"; }
check() {
  name=$1 actual=$2 expected=$3
  if [ "$actual" = "$expected" ]; then printf 'ok: %s = %s\n' "$name" "$actual" | tee -a "$OUT"
  else printf 'FAIL: %s expected %s got %s\n' "$name" "$expected" "$actual" | tee -a "$OUT"; RESULT=FAIL; fi
}
RESULT=PASS

psql -U postgres -X -q -d postgres -c 'drop database if exists task4 with (force)' >/dev/null 2>&1
psql -U postgres -X -q -d postgres -c 'create database task4' >/dev/null 2>&1
for f in "$STUB" "$MIG"/*.sql; do
  printf '### apply %s\n' "$(basename "$f")" >> "$OUT"
  psql -U postgres -X -q -v ON_ERROR_STOP=1 --single-transaction -d "$DB" -f "$f" >> "$OUT" 2>&1
  rc=$?
  if [ "$rc" -ne 0 ]; then printf 'FAIL: apply %s rc=%s\n' "$(basename "$f")" "$rc" | tee -a "$OUT"; exit 1; fi
done
printf 'ok: clean apply of stubs + 8 migrations\n' | tee -a "$OUT"

check vector_version "$(q -c "select extversion from pg_extension where extname='vector'")" "${VECTOR_VERSION:-0.8.7}"
check public_tables "$(q -c "select count(*) from pg_tables where schemaname='public'")" 4
check vector_column "$(q -c "select format_type(a.atttypid,a.atttypmod) from pg_attribute a where a.attrelid='public.document_chunks'::regclass and a.attname='embedding'")" 'vector(384)'
check rls_documents "$(q -c "select relrowsecurity from pg_class where oid='public.documents'::regclass")" t
check rls_chunks "$(q -c "select relrowsecurity from pg_class where oid='public.document_chunks'::regclass")" t
check rls_conversations "$(q -c "select relrowsecurity from pg_class where oid='public.conversations'::regclass")" t
check rls_messages "$(q -c "select relrowsecurity from pg_class where oid='public.messages'::regclass")" t
check storage_policies "$(q -c "select count(*) from pg_policies where schemaname='storage'")" 0
check bucket_private "$(q -c "select public from storage.buckets where id='documents'")" f
check bucket_exists "$(q -c "select count(*) from storage.buckets where id='documents'")" 1
check hnsw_index "$(q -c "select count(*) from pg_indexes where schemaname='public' and indexdef like '%vector_cosine_ops%'")" 1
check match_execute_app_user "$(q -c "select has_function_privilege('app_user','public.match_document_chunks(vector,uuid,uuid[],integer,double precision)','execute')")" t
check match_execute_anon "$(q -c "select has_function_privilege('anon','public.match_document_chunks(vector,uuid,uuid[],integer,double precision)','execute')")" f
check app_user_no_auth_schema "$(q -c "select has_schema_privilege('app_user','auth','usage')")" f
check app_user_no_chunk_insert "$(q -c "select has_table_privilege('app_user','public.document_chunks','insert')")" f
check app_worker_chunk_insert "$(q -c "select has_table_privilege('app_worker','public.document_chunks','insert')")" t

# Apply transaction rollback: a failing file must leave no new table.
psql -U postgres -X -q -d postgres -c 'drop database if exists task4_fail with (force)' >/dev/null 2>&1
psql -U postgres -X -q -d postgres -c 'create database task4_fail' >/dev/null 2>&1
psql -U postgres -X -q -v ON_ERROR_STOP=1 --single-transaction -d task4_fail -f "$STUB" >/dev/null 2>&1
psql -U postgres -X -q -v ON_ERROR_STOP=1 --single-transaction -d task4_fail -f "$MIG"/20261128120000_extensions_and_roles.sql >/dev/null 2>&1
cp "$MIG"/20261128120100_tables.sql /tmp/task4_fail.sql
printf '\nselect 1/0;\n' >> /tmp/task4_fail.sql
psql -U postgres -X -q -v ON_ERROR_STOP=1 --single-transaction -d task4_fail -f /tmp/task4_fail.sql >/dev/null 2>&1
rc=$?
check failure_injection_rc "$rc" 3
check failure_rollback_tables "$(psql -U postgres -X -q -At -d task4_fail -c "select count(*) from pg_tables where schemaname='public'")" 0

# Isolated fixture: two users, two ready documents, normalized 384-d vectors.
q <<'SQL'
insert into auth.users(id) values
  ('11111111-1111-1111-1111-111111111111'),
  ('22222222-2222-2222-2222-222222222222');
insert into public.documents(id,user_id,filename,mime_type,size_bytes,status,ingested_at,chunk_count,storage_path,content_hash)
values
  ('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa','11111111-1111-1111-1111-111111111111','a.txt','text/plain',10,'pending',null,0,'11111111-1111-1111-1111-111111111111/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/x.txt',repeat('a',64)),
  ('bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb','22222222-2222-2222-2222-222222222222','b.txt','text/plain',10,'pending',null,0,'22222222-2222-2222-2222-222222222222/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/x.txt',repeat('b',64));
update public.documents set status='processing', processing_started_at=now() where status='pending';
update public.documents set status='ready', ingested_at=now(), chunk_count=1 where status='processing';
-- Fixture rows are inserted as the superuser; role privileges are asserted separately above.
insert into public.document_chunks(document_id,user_id,chunk_index,content,token_count,page_start,page_end,section,content_hash,embedding_model,embedding_revision,embedding)
values
  ('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa','11111111-1111-1111-1111-111111111111',0,'alpha text',3,1,1,'Intro',repeat('1',64),'sentence-transformers/all-MiniLM-L6-v2','1110a243fdf4706b3f48f1d95db1a4f5529b4d41', ('[' || repeat('0,',383) || '1]')::vector),
  ('bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb','22222222-2222-2222-2222-222222222222',0,'beta text',3,1,1,'Intro',repeat('2',64),'sentence-transformers/all-MiniLM-L6-v2','1110a243fdf4706b3f48f1d95db1a4f5529b4d41', ('[' || repeat('0,',383) || '1]')::vector);
SQL

check fixture_documents "$(q -c "select count(*) from public.documents where status='ready'")" 2
check fixture_chunks "$(q -c "select count(*) from public.document_chunks")" 2

# RLS and retrieval as user A: only A's chunk is visible even with equal vectors.
q <<'SQL' > /tmp/task4-visible.txt
set role app_user;
set request.jwt.claim.sub = '11111111-1111-1111-1111-111111111111';
set request.jwt.claims = '{"sub":"11111111-1111-1111-1111-111111111111","role":"authenticated"}';
select coalesce(string_agg(id::text,',' order by id),'') from public.documents;
select coalesce(string_agg(id::text,',' order by id),'') from public.document_chunks;
reset role;
SQL
check rls_documents_user_a "$(sed -n '1p' /tmp/task4-visible.txt)" 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
check rls_chunks_user_a "$(sed -n '2p' /tmp/task4-visible.txt)" "$(q -c "select id::text from public.document_chunks where user_id='11111111-1111-1111-1111-111111111111'")"

q <<'SQL' > /tmp/task4-retrieval.txt
set role app_user;
set request.jwt.claim.sub = '11111111-1111-1111-1111-111111111111';
set request.jwt.claims = '{"sub":"11111111-1111-1111-1111-111111111111","role":"authenticated"}';
set hnsw.ef_search = 100;
select coalesce(string_agg(chunk_id::text,','),'') from public.match_document_chunks(
  ('[' || repeat('0,',383) || '1]')::vector,
  '11111111-1111-1111-1111-111111111111', null, 8, 0.30);
reset role;
SQL
check retrieval_tenant_isolation "$(cat /tmp/task4-retrieval.txt)" "$(q -c "select id::text from public.document_chunks where user_id='11111111-1111-1111-1111-111111111111'")"

# Mismatched identity must fail closed.
psql -U postgres -X -q -At -d "$DB" -v ON_ERROR_STOP=0 \
  -c "set role app_user; select set_config('request.jwt.claim.sub','11111111-1111-1111-1111-111111111111',true); select * from public.match_document_chunks(('[' || repeat('0,',383) || '1]')::vector, '22222222-2222-2222-2222-222222222222', null, 8, 0.30);" \
  > /tmp/task4-mismatch.txt 2>&1
if grep -q 'does not match the authenticated user' /tmp/task4-mismatch.txt; then
  printf 'ok: mismatched p_user_id rejected\n' | tee -a "$OUT"
else
  printf 'FAIL: mismatched p_user_id was not rejected\n' | tee -a "$OUT"; RESULT=FAIL
fi

printf 'overall=%s\n' "$RESULT" | tee -a "$OUT"
[ "$RESULT" = PASS ]

