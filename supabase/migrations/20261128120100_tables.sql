-- 20261128120100_tables.sql
--
-- Milestone 1 — Database Foundation.
-- Four tables: documents, document_chunks, conversations, messages.
--
-- Ownership is structural. document_chunks and messages carry a denormalized
-- user_id and reach their parent through a composite foreign key
-- (parent_id, user_id). A row whose user_id disagrees with its parent cannot be
-- inserted at all, so a cross-user parent reference is a database error rather
-- than an application bug.
--
-- content_hash has two different meanings and the two are never compared:
--   documents.content_hash       SHA-256 of the raw uploaded bytes (duplicate detection)
--   document_chunks.content_hash SHA-256 of NFKC-normalized chunk text (provenance)
--
-- documents.storage_path is a private object key, never returned by the API.
-- documents.ingestion_attempts is a fencing token: the final commit of an
-- ingestion must present the attempt number it claimed.

-- Resolve the schema pgvector was installed into so vector(384) below is
-- resolvable regardless of the migration role's default search_path.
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

create table public.documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  filename text not null,
  mime_type text not null,
  size_bytes bigint not null,
  page_count integer,
  status text not null default 'pending',
  error_code text,
  error_message text,
  ingestion_attempts integer not null default 0,
  processing_started_at timestamptz,
  ingested_at timestamptz,
  chunk_count integer not null default 0,
  storage_path text not null,
  content_hash text not null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint documents_status_check check (
    status in ('pending','processing','ready','failed','deleting')
  ),
  constraint documents_size_check check (size_bytes > 0),
  constraint documents_page_count_check check (page_count is null or page_count > 0),
  constraint documents_filename_check check (
    length(btrim(filename)) between 1 and 255
    and filename !~ '[/\\]'
    and filename !~ '[[:cntrl:]]'
  ),
  constraint documents_mime_check check (mime_type in (
    'application/pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'text/plain'
  )),
  constraint documents_hash_check check (content_hash ~ '^[0-9a-f]{64}$'),
  constraint documents_storage_path_check check (
    storage_path like user_id::text || '/' || id::text || '/%'
    and position('..' in storage_path) = 0
  ),
  -- Error-state invariant. Moving a failed document to 'deleting' therefore
  -- requires clearing both error fields in the same UPDATE; the deletion flow
  -- does that in the transaction that redacts citations.
  constraint documents_error_state_check check (
    (status = 'failed' and error_code is not null and error_message is not null)
    or (status <> 'failed' and error_code is null and error_message is null)
  ),
  constraint documents_error_code_check check (
    error_code is null or error_code ~ '^[a-z][a-z0-9_]{0,63}$'
  ),
  constraint documents_error_message_check check (
    error_message is null or length(error_message) <= 500
  ),
  constraint documents_attempts_check check (ingestion_attempts between 0 and 3),
  constraint documents_chunk_count_check check (chunk_count >= 0),
  constraint documents_processing_started_check check (
    status <> 'processing' or processing_started_at is not null
  ),
  constraint documents_ready_check check (
    status <> 'ready' or (ingested_at is not null and chunk_count > 0)
  ),
  constraint documents_metadata_check check (jsonb_typeof(metadata) = 'object'),
  constraint documents_id_user_id_key unique (id, user_id),
  constraint documents_storage_path_key unique (storage_path)
);

-- One active document per (user, raw bytes). A row in `deleting` does not block
-- a re-upload while its storage cleanup finishes, so the two rows may briefly
-- share a hash. That overlap is intentional and recorded in the design.
create unique index documents_user_content_hash_active_key
  on public.documents (user_id, content_hash)
  where status <> 'deleting';

create table public.document_chunks (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null,
  user_id uuid not null references auth.users(id) on delete cascade,
  chunk_index integer not null,
  content text not null,
  token_count integer not null,
  page_start integer,
  page_end integer,
  section text,
  content_hash text not null,
  embedding_model text not null,
  embedding_revision text not null,
  embedding vector(384) not null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  constraint document_chunks_document_owner_fkey
    foreign key (document_id, user_id)
    references public.documents (id, user_id) on delete cascade,
  constraint document_chunks_chunk_index_check check (chunk_index >= 0),
  constraint document_chunks_content_check check (length(btrim(content)) > 0),
  constraint document_chunks_token_count_check check (token_count between 1 and 256),
  constraint document_chunks_page_range_check check (
    (page_start is null and page_end is null)
    or (page_start is not null and page_end is not null
        and page_start >= 1 and page_end >= page_start)
  ),
  constraint document_chunks_section_check check (
    section is null or length(btrim(section)) > 0
  ),
  constraint document_chunks_hash_check check (content_hash ~ '^[0-9a-f]{64}$'),
  constraint document_chunks_model_check check (
    length(btrim(embedding_model)) > 0
    and length(btrim(embedding_revision)) > 0
  ),
  constraint document_chunks_metadata_check check (jsonb_typeof(metadata) = 'object'),
  constraint document_chunks_document_index_key unique (document_id, chunk_index)
);

-- No unique (document_id, content_hash): overlap and repeated boilerplate
-- legitimately repeat text. Idempotency comes from the fenced
-- delete-then-insert in the final ingestion transaction, not from this table.

create table public.conversations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  title text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint conversations_title_check check (
    title is null or length(btrim(title)) between 1 and 200
  ),
  constraint conversations_id_user_id_key unique (id, user_id)
);

create table public.messages (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid not null,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null,
  content text not null,
  citations jsonb not null default '[]'::jsonb,
  answer_status text,
  model text,
  input_tokens integer,
  output_tokens integer,
  total_tokens integer,
  -- clock_timestamp(), not now(): both rows of one turn must be orderable.
  created_at timestamptz not null default clock_timestamp(),
  constraint messages_conversation_owner_fkey
    foreign key (conversation_id, user_id)
    references public.conversations (id, user_id) on delete cascade,
  constraint messages_role_check check (role in ('user','assistant')),
  constraint messages_content_check check (length(btrim(content)) > 0),
  constraint messages_citations_shape_check check (
    case when jsonb_typeof(citations) = 'array'
         then jsonb_array_length(citations) <= 20
         else false end
  ),
  constraint messages_user_fields_check check (
    role <> 'user' or (
      citations = '[]'::jsonb
      and answer_status is null
      and model is null
      and input_tokens is null
      and output_tokens is null
      and total_tokens is null
    )
  ),
  constraint messages_assistant_status_check check (
    role <> 'assistant' or answer_status is not null
  ),
  constraint messages_answer_status_check check (
    answer_status is null
    or answer_status in ('answered','insufficient_evidence','blocked')
  ),
  constraint messages_answered_citations_check check (
    case when answer_status = 'answered'
         then jsonb_typeof(citations) = 'array'
              and jsonb_array_length(citations) >= 1
         else true end
  ),
  constraint messages_empty_citations_check check (
    answer_status is null
    or answer_status = 'answered'
    or citations = '[]'::jsonb
  ),
  constraint messages_model_check check (
    model is null or length(btrim(model)) > 0
  ),
  constraint messages_tokens_check check (
    (input_tokens is null or input_tokens >= 0)
    and (output_tokens is null or output_tokens >= 0)
    and (total_tokens is null or total_tokens >= 0)
    and (
      total_tokens is null or input_tokens is null or output_tokens is null
      or total_tokens = input_tokens + output_tokens
    )
  )
);

comment on table public.documents is
  'Uploaded document metadata and ingestion state. One row per active (user_id, content_hash).';
comment on column public.documents.content_hash is
  'SHA-256 of the raw uploaded bytes, lowercase hex. Duplicate detection only; never compared with document_chunks.content_hash.';
comment on column public.documents.storage_path is
  'Private Storage object key, {user_id}/{document_id}/{uuid}.{ext}. Never returned by the API or logged.';
comment on column public.documents.ingestion_attempts is
  'Fencing token, 0..3. The final ingestion commit must present the attempt number it claimed.';
comment on column public.documents.chunk_count is
  'Set in the same transaction that writes chunks and sets status=ready.';
comment on column public.documents.status is
  'pending -> processing -> ready|failed; failed -> pending on retry; any non-deleting -> deleting. Enforced by trigger.';

comment on table public.document_chunks is
  'Chunk text, citation metadata, and a 384-dimension normalized embedding. Cascades from documents.';
comment on column public.document_chunks.content_hash is
  'SHA-256 of NFKC-normalized chunk text, lowercase hex. Provenance only; not unique and never compared with documents.content_hash.';
comment on column public.document_chunks.token_count is
  'Encoded MiniLM tokens including [CLS]/[SEP]. 1..256; target <= 220.';
comment on column public.document_chunks.embedding is
  'L2-normalized all-MiniLM-L6-v2 vector. Cosine distance via <=>.';

comment on table public.conversations is
  'Conversation owned by one user. Title is set once from the first persisted question.';

comment on table public.messages is
  'Append-only conversation turns. Assistant rows carry an immutable citation snapshot.';
comment on column public.messages.citations is
  'Immutable JSONB snapshot, snake_case keys, at most 20 elements. Only snippet may change, and only to the exact value [source deleted], while the source document is deleting.';
comment on column public.messages.answer_status is
  'answered | insufficient_evidence | blocked. Required for assistant rows, null for user rows.';
