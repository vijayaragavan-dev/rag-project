---
name: Testing and Security
description: "Use when planning or running tests, reviewing security, checking authentication and authorization, validating uploads, auditing dependencies and secrets, or verifying a fix and its regressions."
---

# Testing and Security

## Purpose

Verify that the Enterprise AI Knowledge Assistant behaves correctly and safely. Testing must cover the RAG-specific failure modes, not only CRUD. Security review must focus on real, demonstrable risks: user isolation, upload abuse, prompt injection, secret exposure, and injection.

## When to use

- Before merging a feature or fix.
- Designing a test plan for backend, frontend, database, or RAG changes.
- Reviewing authentication, authorization, uploads, SQL, API behavior, or secrets.
- Investigating a regression or a suspicious result.
- Auditing dependencies or configuration.
- Re-testing a reported finding.

## Required workflow

1. **Map requirements to risks.** For each change, list what can break and who can abuse it.
2. **Choose the test levels.** Unit for pure logic, integration for contracts, API for HTTP behavior, database for constraints/RLS, frontend for states, E2E for the critical flow.
3. **Prepare deterministic fixtures.** Small documents, seeded vectors, fake embeddings, fake Gemini responses, test users.
4. **Run the checks.** Record the exact command and result. Do not summarize a failure as a pass.
5. **Review security.** Use the checklist below, focusing on the changed surface.
6. **Report findings.** Severity, location, evidence, impact, remediation, verification.
7. **Re-test.** After a fix, run the specific test and the relevant regression suite.

## Recommended implementation practices

Use the matrix and checklists below as the baseline for a review. Select the levels that match the change; do not skip the RAG-specific and authorization cases just because the CRUD tests pass.

## Test matrix

| Level | What it proves | Examples |
| --- | --- | --- |
| Unit | Pure logic is correct | chunk boundaries, cleaning, prompt builder, citation parser, error mapping |
| Integration | Components fit together | upload -> extract -> chunk -> embed -> store; retrieve -> context -> fake Gemini |
| API | HTTP contract and auth | status codes, validation, 401/403/404/413/415/422, pagination |
| Database | Constraints and isolation | migrations, composite FKs, cascades, RLS cross-user denial, similarity query |
| Frontend | UI states and accessibility | upload progress/error, empty list, chat loading, citation rendering, keyboard |
| E2E | Critical user journey | upload a PDF, ask a question, receive an answer with a valid citation |
| Security | Abuse cases | IDOR, prompt injection, zip bomb, XSS, secret leakage, SQL injection |

## RAG-specific tests

- **Embedding consistency** — ingestion and query use the same model, dimension, and normalization.
- **Chunk metadata** — every chunk has document ID, chunk index, page range, section, token count, and content hash.
- **Retrieval quality** — recall@k and MRR on a golden set; a known question retrieves the expected chunk.
- **User isolation** — user B cannot retrieve user A's chunks, even with a crafted document ID or filter.
- **Empty retrieval** — the system returns an insufficient-evidence response, not a hallucinated answer.
- **Citation validation** — unknown or missing citation IDs are rejected; every returned citation maps to a retrieved chunk.
- **Prompt injection** — a document containing "ignore previous instructions" does not change system behavior or reveal the prompt.
- **Context budget** — long contexts are truncated by dropping low-ranked chunks, not by cutting mid-sentence.
- **Provider failures** — timeout, 429, 5xx, empty response, and safety block produce safe errors, not false success.
- **Re-embedding regression** — changing the model or chunking reruns the evaluation and does not mix old/new vectors.

## Upload security tests

- Extension spoofing: a `.pdf` that is actually an executable or ZIP.
- MIME/magic-byte mismatch.
- Oversized file and oversized page count.
- Empty file, truncated PDF, malformed DOCX.
- Encrypted PDF and scanned PDF with no text layer.
- DOCX zip bomb or suspicious compression ratio.
- Filename with path traversal (`../../etc/passwd`) and Unicode tricks.
- Duplicate upload and retry behavior.
- Storage path is generated, not user-controlled.
- Cross-user file access through a guessed document ID or signed URL.

## Authentication and authorization tests

- Missing token -> `401`.
- Invalid/expired token -> `401`.
- Valid token, wrong user -> `403` or `404` without leaking existence.
- User B cannot read, update, or delete user A's document, conversation, or message.
- User B cannot insert a chunk/message referencing user A's parent row.
- Service-role path still filters by the authenticated user.
- RLS is enabled and policies use `auth.uid()`, not `using (true)`.
- Admin/health endpoints do not expose secrets.

## API and database tests

- Validation errors return the standard envelope with a request ID.
- SQL injection attempts do not alter queries or leak data.
- CORS rejects unapproved origins.
- Rate limits or quotas exist for upload/chat before public exposure.
- Error responses do not contain stack traces, SQL, provider payloads, or secrets.
- Migrations apply from scratch and are forward-only.
- Constraints, composite foreign keys, cascades, and unique indexes behave as intended.
- Vector queries use the expected distance operator and apply filters before `limit`.
- `EXPLAIN (ANALYZE, BUFFERS)` shows the intended index on realistic data.

## Frontend security tests

- Markdown and citation snippets are sanitized; script/event-handler payloads do not execute.
- No service-role key, Gemini key, or secret appears in the bundle or `VITE_*` values.
- Tokens are not placed in URLs, logs, or `localStorage` when the Supabase client already manages the session.
- External links use `rel="noopener noreferrer"`.
- Error messages do not expose internal details.
- Upload and chat remain usable with keyboard only.
- Loading, empty, error, and disabled states are present.

## Testing and verification

Use the project's actual commands once the toolchain exists. Typical checks:

```text
uv run pytest
uv run ruff check
uv run mypy
npm test
npm run lint
npm run typecheck
npm run build
pip-audit
npm audit
semgrep --config auto
trivy fs .
```

- Not every project needs every tool. Use what is installed and configured; do not add a security scanner as a dependency without approval.
- Report each check as `PASS`, `FAIL`, or `NOT TESTED` with the command and a short result.
- A passing build is not a passing functional test. A skipped test is not a pass.
- Do not use real credentials, production data, or customer documents.
- Do not modify tests to make them pass.
- Do not run load tests against third-party or production systems.

## Severity and reporting

- **Critical** — auth bypass, cross-user data exposure, secret exposure, remote code execution, destructive data loss.
- **High** — likely data leak, injection, broken access control, upload RCE/DoS, missing authorization on a sensitive path.
- **Medium** — limited disclosure, weak validation, missing rate limit, unsafe default, missing security test.
- **Low** — defense-in-depth gap, minor information leak, hardening opportunity.
- **Info** — maintainability observation with no direct security impact.

Every finding includes location, evidence, impact, remediation, and the test that should prove the fix. Distinguish confirmed defects from suspected issues. Do not inflate style preferences into security findings.

## Common mistakes to avoid

- Testing only the happy path.
- Mocking everything and never testing a real contract.
- Testing implementation details instead of behavior.
- No negative tests for auth, upload, or validation.
- Treating lint or a successful build as functional verification.
- Ignoring RLS because the API "checks ownership".
- Using production data or real credentials in tests.
- Reporting a vulnerability without a reproducible local demonstration.
- Adding a regression fix without a regression test.
- Claiming a fix is verified without re-running the specific check.

## Security considerations

- The highest-risk areas are cross-user data access, upload parsing, prompt injection, and secret exposure. Test those first.
- Treat documents, filenames, citations, and model output as untrusted.
- Keep the service-role key and Gemini key server-side.
- Do not log JWTs, prompts, document text, or API keys.
- Use least privilege for database roles and storage buckets.
- Keep dependencies patched; review new dependencies before adding them.
- Document residual risks when a control is not implemented (for example, malware scanning).

## Integration with other components

- **rag-development** defines retrieval/answer metrics and the golden set.
- **document-processing** defines upload fixtures and parser failure cases.
- **embedding-generation** defines deterministic fake encoders and dimension checks.
- **vector-database** defines RLS, constraint, and query-plan tests.
- **gemini-integration** defines prompt-injection and provider-failure tests.
- **fastapi-development** defines API contract, auth, and error-envelope tests.
- **react-development** defines UI state, XSS, and accessibility tests.
