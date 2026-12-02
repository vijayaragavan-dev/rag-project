-- 20261128120400_rls_policies.sql
--
-- Milestone 1 — Database Foundation.
-- Row Level Security: enable, force, and define the owner and worker policies.
--
-- FORCE matters because a table owner would otherwise bypass its own policies.
-- Neither app role owns a table, so this is defense in depth against a future
-- ownership change. No policy here uses USING (true) for user data.
--
-- Policies are permissive and therefore OR-ed. For UPDATE, PostgreSQL requires
-- the old row to pass at least one USING expression and the new row to pass at
-- least one WITH CHECK expression.

alter table public.documents enable row level security;
alter table public.documents force row level security;
alter table public.document_chunks enable row level security;
alter table public.document_chunks force row level security;
alter table public.conversations enable row level security;
alter table public.conversations force row level security;
alter table public.messages enable row level security;
alter table public.messages force row level security;

-- ---------------------------------------------------------------------------
-- app_user: request path, owner-scoped only
-- ---------------------------------------------------------------------------

create policy documents_owner_select on public.documents
  for select to app_user
  using (auth.uid() = user_id);

create policy documents_owner_insert on public.documents
  for insert to app_user
  with check (auth.uid() = user_id);

-- The request role may move a document to 'deleting' but must never produce
-- 'processing'; only the worker's claim policy can do that.
create policy documents_owner_update on public.documents
  for update to app_user
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id and status <> 'processing');

-- The row is deleted only after the storage object is gone and citations have
-- been redacted, so deletion requires the 'deleting' state.
create policy documents_owner_delete on public.documents
  for delete to app_user
  using (auth.uid() = user_id and status = 'deleting');

-- app_user has SELECT only on chunks; the policy matches the grant.
create policy document_chunks_owner_select on public.document_chunks
  for select to app_user
  using (auth.uid() = user_id);

-- Genuine ALL: app_user holds SELECT, INSERT, DELETE, and column-level
-- UPDATE (title, updated_at) on conversations.
create policy conversations_owner_all on public.conversations
  for all to app_user
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

-- Messages: no DELETE grant (conversation deletion cascades); UPDATE is
-- column-limited to citations for the redaction path.
create policy messages_owner_select on public.messages
  for select to app_user
  using (auth.uid() = user_id);

create policy messages_owner_insert on public.messages
  for insert to app_user
  with check (auth.uid() = user_id);

create policy messages_owner_update on public.messages
  for update to app_user
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

-- ---------------------------------------------------------------------------
-- app_worker: job discovery, claim, and owner-scoped chunk work
-- ---------------------------------------------------------------------------

-- Job discovery and claim before owner claims are set. The worker sees only
-- rows in an actionable state, never the whole table.
create policy documents_worker_jobs_select on public.documents
  for select to app_worker
  using (status in ('pending','processing','deleting'));

create policy documents_worker_jobs_claim on public.documents
  for update to app_worker
  using (status = 'pending')
  with check (status = 'processing');

-- Typed failure or stale sweep, before or without owner claims.
create policy documents_worker_jobs_fail on public.documents
  for update to app_worker
  using (status = 'processing')
  with check (status = 'failed');

-- Owner-scoped access after the worker sets claims to the document owner.
create policy documents_worker_owner_select on public.documents
  for select to app_worker
  using (auth.uid() = user_id);

create policy documents_worker_owner_update on public.documents
  for update to app_worker
  using (auth.uid() = user_id and status = 'processing')
  with check (auth.uid() = user_id and status in ('ready','failed'));

-- Reconciliation of rows already marked deleting; no claims required.
create policy documents_worker_deleting_delete on public.documents
  for delete to app_worker
  using (status = 'deleting');

create policy document_chunks_worker_owner_all on public.document_chunks
  for all to app_worker
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

-- Residual risk, recorded in the design: app_worker is a LOGIN role and can
-- call set_config with any sub. RLS protects against application bugs, not a
-- compromised worker credential. Credential custody is the real boundary.
