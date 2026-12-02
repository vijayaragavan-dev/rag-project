-- 20261128120700_storage.sql
--
-- Milestone 1 — Database Foundation.
-- Private bucket for original documents.
--
-- ADR 0003 (approved by the user on 2026-12-01), Option A: the bucket is private
-- and there are deliberately ZERO storage policies for `authenticated` or
-- `anon`. A direct client read returns no rows. All access is authorized by the
-- FastAPI backend and delivered through short-lived signed URLs after an
-- ownership and status check. The service role bypasses storage RLS, so the
-- backend must enforce the {user_id}/{document_id}/{uuid}.{ext} path convention
-- itself; it is not a substitute for an ownership check.
--
-- This migration has never been applied, so the rejected
-- `documents_storage_owner_select` statement is removed here rather than in a
-- forward migration. Historical evidence that asserted the old policy remains
-- immutable and will fail against this corrected file by design.

insert into storage.buckets (id, name, public)
values ('documents', 'documents', false)
on conflict (id) do nothing;
