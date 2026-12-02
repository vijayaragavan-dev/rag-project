---
name: Vector Database
description: "Use when designing or changing the Supabase PostgreSQL/pgvector schema, migrations, vector indexes, similarity queries, Row Level Security, ownership constraints, or query performance."
---

# Vector Database

## Purpose

Store document chunks and their embeddings in Supabase PostgreSQL with pgvector, retrieve the nearest authorized chunks efficiently, and enforce user ownership in the database. The database is the source of truth for document, chunk, conversation, and message state.

## When to use

- Creating or changing the `documents`, `document_chunks`, `conversations`, or `messages` schema.
- Adding a pgvector column, HNSW index, or similarity function.
- Writing migrations, constraints, triggers, or RLS policies.
- Investigating slow retrieval, wrong nearest neighbors, or cross-user data exposure.
- Reviewing a query plan or index usage.
- Testing database constraints, cascades, or RLS.

## Required workflow

1. **Model the entities and ownership.** Identify the parent/child relationships and who owns each row.
2. **Write a forward migration.** Use a timestamped filename in `supabase/migrations/`. Include extensions, tables, constraints, indexes, triggers, functions, and policies.
3. **Enforce ownership structurally.** Use `user_id` columns, composite foreign keys, and RLS. Do not rely on application code alone.
4. **Add the vector index.** Use `vector(384)` and an HNSW index with `vector_cosine_ops`.
5. **Write the similarity query/function.** Filter by ownership and optional document before applying the limit.
6. **Test from scratch.** Apply all migrations on a clean test database, seed data, and run constraint, cascade, RLS, and similarity tests.
7. **Inspect the plan.** Run `EXPLAIN (ANALYZE, BUFFERS)` on a realistic dataset.
8. **Report the migration and evidence.** State how to apply it, what it changes, and what remains unverified.

## Recommended implementation practices

Use the schema, query, RLS, performance, and migration guidance below as a baseline. Adapt names and columns to the actual contract; do not add fields without a consumer.

### Recommended schema

This is a starting point, not a mandate. Keep the fields the application actually uses.

```sql
create extension if not exists vector;

create table public.documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  filename text not null,
  mime_type text not null,
  size_bytes bigint not null check (size_bytes > 0),
  page_count integer check (page_count is null or page_count > 0),
  status text not null default 'pending'
    check (status in ('pending', 'processing', 'ready', 'failed')),
  error_message text,
  storage_path text not null,
  content_hash text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, user_id)
);

create table public.document_chunks (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null,
  user_id uuid not null references auth.users(id) on delete cascade,
  chunk_index integer not null check (chunk_index >= 0),
  content text not null check (length(content) > 0),
  token_count integer not null check (token_count > 0),
  page_start integer,
  page_end integer,
  section text,
  content_hash text not null,
  metadata jsonb not null default '{}'::jsonb,
  embedding vector(384) not null,
  created_at timestamptz not null default now(),
  unique (document_id, chunk_index),
  unique (document_id, content_hash),
  foreign key (document_id, user_id)
    references public.documents (id, user_id)
    on delete cascade
);

create index document_chunks_embedding_hnsw
  on public.document_chunks
  using hnsw (embedding vector_cosine_ops);

create index document_chunks_user_document_idx
  on public.document_chunks (user_id, document_id);

create table public.conversations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  title text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, user_id)
);

create table public.messages (
  id uuid primary key default gen_random_uuid(),
  conversation_id uuid not null,
  user_id uuid not null references auth.users(id) on delete cascade,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  citations jsonb not null default '[]'::jsonb,
  token_count integer,
  created_at timestamptz not null default now(),
  foreign key (conversation_id, user_id)
    references public.conversations (id, user_id)
    on delete cascade
);

create index messages_conversation_created_idx
  on public.messages (conversation_id, created_at);
```

Why the composite foreign keys: they prevent a user from inserting a chunk that references another user's document, or a message that references another user's conversation. A plain `document_id` foreign key checks existence, not ownership.

### Updated-at trigger

```sql
create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create trigger documents_set_updated_at
before update on public.documents
for each row execute function public.set_updated_at();

create trigger conversations_set_updated_at
before update on public.conversations
for each row execute function public.set_updated_at();
```

Keep the function simple. Do not make it `security definer`.

### Similarity query

Use cosine distance (`<=>`) and return citation metadata:

```sql
create or replace function public.match_document_chunks(
  query_embedding vector(384),
  match_count integer default 8,
  filter_document_id uuid default null,
  min_similarity double precision default 0.0
)
returns table (
  chunk_id uuid,
  document_id uuid,
  document_name text,
  chunk_index integer,
  content text,
  page_start integer,
  page_end integer,
  section text,
  similarity double precision
)
language sql
stable
security invoker
set search_path = public
as $$
  select
    c.id as chunk_id,
    c.document_id,
    d.filename as document_name,
    c.chunk_index,
    c.content,
    c.page_start,
    c.page_end,
    c.section,
    1 - (c.embedding <=> query_embedding) as similarity
  from public.document_chunks c
  join public.documents d on d.id = c.document_id
  where (filter_document_id is null or c.document_id = filter_document_id)
    and 1 - (c.embedding <=> query_embedding) >= min_similarity
  order by c.embedding <=> query_embedding
  limit least(greatest(match_count, 1), 50);
$$;
```

- `security invoker` keeps RLS in force.
- `set search_path = public` prevents object-resolution surprises.
- `least(greatest(...))` bounds the result size.
- Apply the ownership filter through RLS; if the backend uses a service-role connection, it must pass and enforce `user_id` explicitly in a separate function/query.
- Do not filter after `limit`. The candidate set must be authorized before ranking is limited.

### Row Level Security

```sql
alter table public.documents enable row level security;
alter table public.document_chunks enable row level security;
alter table public.conversations enable row level security;
alter table public.messages enable row level security;

create policy documents_owner_all on public.documents
for all
using (auth.uid() = user_id)
with check (auth.uid() = user_id);

create policy document_chunks_owner_all on public.document_chunks
for all
using (auth.uid() = user_id)
with check (auth.uid() = user_id);

create policy conversations_owner_all on public.conversations
for all
using (auth.uid() = user_id)
with check (auth.uid() = user_id);

create policy messages_owner_all on public.messages
for all
using (auth.uid() = user_id)
with check (auth.uid() = user_id);
```

- Cover `select`, `insert`, `update`, and `delete`. `for all` with both `using` and `with check` is concise and correct for owner-only rows.
- Never use `using (true)` for user data.
- The service role bypasses RLS. A backend using it must still filter by the authenticated user.
- Test with anon, user A, user B, and service role. User B must see zero rows owned by user A.

### Performance guidance

- Use `EXPLAIN (ANALYZE, BUFFERS)` on a dataset large enough to be meaningful.
- Confirm the HNSW index is used for the vector ordering. Selective filters may cause the planner to choose a different path; measure both.
- HNSW defaults (`m=16`, `ef_construction=64`) are a starting point. Tune `hnsw.ef_search` per query or session when recall/latency needs it.
- Keep the vector column `not null` for chunks that are ready. Do not store placeholder zero vectors.
- Index foreign keys and common filters (`user_id`, `document_id`, `conversation_id`).
- Avoid `select *` in application queries. Return only the columns needed for the response.
- For small datasets, an exact scan can be faster. Do not add indexes or tuning that the query does not use.

### Migrations

- Filename format: `YYYYMMDDHHMMSS_description.sql`, for example `20261128120000_initial_schema.sql`.
- Never edit an applied migration in a shared environment. Add a new one.
- Make migrations deterministic. Do not depend on rows that may not exist.
- For destructive changes, provide a backfill and rollback plan and get project-manager approval.
- Seed data goes in `supabase/seed.sql` and must be safe to re-run.
- Update the backend repository and tests when a column, type, or constraint changes. A schema change without a consumer update is incomplete.

## Common mistakes to avoid

- Using `vector(1536)` or an unconstrained `vector` with a 384-dimensional model.
- Using L2 (`<->`) or inner product (`<#>`) while the embeddings are normalized for cosine.
- Filtering after `limit`, which can return unauthorized or irrelevant candidates.
- RLS enabled with no policies, or policies using `using (true)`.
- Forgetting `with check`, allowing a user to insert a row for another user.
- Relying on a plain foreign key for ownership instead of a composite key or trigger.
- Service-role queries that skip the `user_id` filter.
- Editing applied migrations.
- Storing embeddings as JSON or text.
- Adding indexes without checking the query plan.
- `security definer` functions with an unpinned `search_path`.
- Destructive migrations without a backup/rollback plan.

## Security considerations

- Treat the database as the last line of defense for user isolation. RLS must be correct even if the API has a bug.
- Do not expose the service-role key to the frontend or to client-side Supabase calls.
- Use parameterized SQL and avoid dynamic SQL. If dynamic SQL is unavoidable, validate identifiers against an allowlist.
- Pin `search_path` on functions, especially `security definer` functions.
- Grant the minimum privileges needed. Do not give application roles `bypassrls`.
- Do not log SQL parameters that contain document text or personal data.
- Test RLS with real JWT claims, not only as the table owner.

## Testing and verification

- Apply all migrations from scratch on a clean database.
- Test primary keys, composite foreign keys, unique constraints, check constraints, and cascades.
- Test document deletion removes chunks; conversation deletion removes messages.
- Test cross-user access: user B cannot select, insert, update, or delete user A's rows.
- Test the similarity function with seeded vectors: known nearest neighbor, document filter, similarity floor, limit, and empty result.
- Run `EXPLAIN (ANALYZE, BUFFERS)` for the vector query and record whether the HNSW index is used.
- Report exact SQL commands and results. Do not claim RLS works without a cross-user test.

## Integration with other components

- **document-processing** produces the chunk metadata stored in `document_chunks`.
- **embedding-generation** produces normalized `vector(384)` values.
- **rag-development** calls the similarity function and builds citations from the returned metadata.
- **fastapi-development** owns the repository layer, user context, and error mapping.
- **testing-and-security** reviews RLS, SQL injection, and query-plan evidence.
