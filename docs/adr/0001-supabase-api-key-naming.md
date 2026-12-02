# ADR 0001 — Supabase API key naming and the secret-key boundary

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Project manager
- **Supersedes:** None

## Context

The nine architecture documents were drafted with the legacy Supabase key names: `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, and `VITE_SUPABASE_ANON_KEY`. Supabase has since introduced the `sb_publishable_...` and `sb_secret_...` key formats and is retiring the legacy `anon` and `service_role` JWTs in early 2027.

`AGENTS.md` §8 was updated to the new names during the Milestone 1 preflight, which left the repository internally inconsistent: the same setting was documented under two different names. A setting that has two names will eventually be implemented twice, or read from the wrong one.

This project has no deployment, no `.env`, and no application code, so there is no compatibility burden to preserve.

## Options considered

1. **Revert to the legacy names everywhere.** Consistent, but a new project would be built on keys that are retired within months, requiring a rename and a rotation almost immediately.
2. **Adopt the new names everywhere.** Slightly more editing now; matches the platform direction and `AGENTS.md`.
3. **Accept both names with aliases.** Rejected. Two accepted spellings invite configuration drift, and a startup that silently accepts a stale name hides a real deployment error.

## Decision

- The backend reads `SUPABASE_SECRET_KEY` (required, `SecretStr`, server-only). It accepts either an `sb_secret_...` key or a legacy `service_role` JWT as its **value**; no code change is needed when the legacy form is retired, only a key rotation.
- The backend does not read a publishable or anon key at all. `SUPABASE_PUBLISHABLE_KEY` is documented for frontend parity only.
- The frontend reads `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, and `VITE_API_BASE_URL`. These are public at build time.
- No aliases. Startup validation names the expected variable and fails; it never accepts an alternative spelling.
- The Postgres role `service_role` and the JWT `role` claim values (`anon`, `authenticated`, `service_role`) keep their existing names. They are database and token concepts, not API keys. Rejecting a token whose `role` claim is `anon` or `service_role` is unchanged.

## Consequences

- `.env.example` and the settings model use the new names only.
- The migration and verification SQL is unaffected: it operates on Postgres roles, not API keys.
- Documents updated: `api-contracts.md`, `authentication-and-authorization.md`, `architecture-decisions.md`, `security-design.md`, `system-overview.md`, and the `fastapi-development` skill's settings example.
- A reader who searches for the legacy names will find only role and claim references, which is the intended signal.

## Verification

- `grep -R "SUPABASE_SERVICE_ROLE_KEY\|SUPABASE_ANON_KEY\|VITE_SUPABASE_ANON_KEY" docs .opencode AGENTS.md` returns matches only in this record, which documents the retired names on purpose. No configuration variable, settings example, or environment template uses them.
- At backend scaffold time: the settings model exposes `supabase_secret_key: SecretStr`; the frontend example lists only the three public `VITE_*` names; a bundle scan finds no secret.

## Status of this record

The naming decision is **decided**. No code, settings module, or bundle exists, so the implementation-level checks above are **not yet run**.
