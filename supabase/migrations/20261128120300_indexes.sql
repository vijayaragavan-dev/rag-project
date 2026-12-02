-- 20261128120300_indexes.sql
--
-- Milestone 1 — Database Foundation.
-- Query-support indexes and the HNSW vector index.
--
-- The partial unique index documents_user_content_hash_active_key is created
-- with the table in 20261128120100 because it is a uniqueness rule, not only a
-- performance index. It is not repeated here.
--
-- HNSW parameters (m=16, ef_construction=64) are starting values, not tuned
-- values. Tuning is gated on EXPLAIN (ANALYZE, BUFFERS) and a recall
-- measurement against an exact scan; see docs/architecture/database-design.md
-- §7 and §12.6.

-- Resolve the extension schema so vector_cosine_ops is resolvable.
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

  perform set_config('search_path', format('public, %I, pg_temp', v_schema), false);
end;
$$;

-- Document listing, newest first, scoped to the owner.
create index documents_user_created_idx
  on public.documents (user_id, created_at desc);

-- Worker claim: oldest pending first.
create index documents_pending_created_idx
  on public.documents (created_at)
  where status = 'pending';

-- Stale sweep: rows processing longer than the window.
create index documents_processing_started_idx
  on public.documents (processing_started_at)
  where status = 'processing';

-- Deletion reconciliation: rows waiting for storage cleanup.
create index documents_deleting_updated_idx
  on public.documents (updated_at)
  where status = 'deleting';

-- Owner-scoped chunk lookups and citation availability checks.
create index document_chunks_user_document_idx
  on public.document_chunks (user_id, document_id);

-- Approximate nearest neighbour over cosine distance. Embeddings are stored
-- L2-normalized, so cosine distance is the correct metric.
create index document_chunks_embedding_hnsw
  on public.document_chunks using hnsw (embedding vector_cosine_ops)
  with (m = 16, ef_construction = 64);

-- Conversation list, newest first, stable tie-break by id.
create index conversations_user_updated_idx
  on public.conversations (user_id, updated_at desc, id desc);

-- Message pagination in ascending order within a conversation.
create index messages_conversation_created_idx
  on public.messages (conversation_id, created_at, id);
