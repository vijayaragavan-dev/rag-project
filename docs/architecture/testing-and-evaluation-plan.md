# Testing and Evaluation Plan — Enterprise AI Knowledge Assistant

**Status: Proposed design — not implemented or tested.**

- **Date:** 2026-11-28
- **Owner:** `qa-security-reviewer` (review), with backend, database, RAG, and frontend owners for their suites.
- **Authority:** `architecture-decisions.md` D13, plus the contracts in the other eight documents.
- **Scope:** test levels, environments, fixtures, database/RLS/concurrency tests, API and frontend tests, end-to-end journeys, the 25-question evaluation set, metrics and targets, CI gates, and reporting for v1.
- **Evidence:** the backend foundation suites exist and pass locally (182 offline tests, plus 3 opt-in live database tests against a disposable PostgreSQL instance). No RAG, retrieval, generation, database-RLS, API-auth, or frontend tests exist yet, no migration has been applied to Supabase, and no evaluation has been performed. Everything below about those areas is **Proposed**.

## 1. Purpose and evidence standard

The system can fail silently: wrong chunks, truncated embeddings, fabricated citations, cross-user leakage, or a deletion that leaves data behind. Testing must localize failures to a stage and prove the contracts, not only the happy path.

Every report distinguishes:

- **Verified:** backed by a command result, test output, query plan, or manual check with evidence.
- **Partially verified:** some checks passed, others were not run.
- **Not verified:** no evidence; state what is missing.

"This should work" is not verification. A control is done when its test exists, passes, and the evidence is recorded.

## 2. Test strategy

```text
        E2E (few, critical journeys)
      Frontend component/state tests
    API contract and authorization tests
  Integration: upload -> ingest -> retrieve -> answer
Database: migrations, constraints, RLS, plans, concurrency
Unit: pure stages, parsers, chunking, prompts, citation validation
```

| Level | Proves | Default suite? |
| --- | --- | --- |
| Unit | Pure logic and deterministic transforms. | Yes. |
| Integration | Components fit with a test database and fakes. | Yes. |
| API | HTTP contract, auth, errors, persistence rules. | Yes. |
| Database | Schema, constraints, cascades, RLS, retrieval, plans, concurrency. | Yes, with a disposable database. |
| Frontend | States, accessibility, sanitization, API integration. | Yes. |
| E2E | Critical user journeys in a browser. | Nightly or pre-release. |
| Live provider | Real Gemini/Supabase behavior. | Skipped by default; explicit opt-in. |

## 3. Environments and isolation

- **Unit/integration:** no network, no model download, no real Supabase, no real Gemini. Use fakes and fixed fixtures.
- **Database:** a disposable PostgreSQL instance with the `vector` extension, Supabase-compatible `auth.users`/`auth.uid()` shims, the `authenticated`/`anon` roles, and a non-superuser owner. Apply all migrations from scratch for each run. Seed deterministic vectors and users.
- **API:** `httpx.AsyncClient` with `ASGITransport`; dependency overrides for `AuthContext`, repositories, encoder, Gemini, and storage. No real network.
- **Frontend:** Vitest + React Testing Library with a mocked API client; Playwright for E2E.
- **Live:** a separate environment with real credentials, explicitly enabled, never part of the default CI gate. Never point tests at production.

**Determinism rules:** fixed UUIDs, fixed timestamps where ordering matters, fixed vectors, fixed prompts, no random seeds without recording them. The per-request nonce is the only intentional randomness in prompt tests; assert its presence and uniqueness, not its value.

## 4. Fixtures and fakes

### 4.1 Document fixtures

- Normal multi-page PDF with headings, a table, and Unicode text.
- PDF with one empty page; PDF with 301 pages; encrypted PDF; truncated PDF; scanned PDF.
- DOCX with paragraphs, headings, and tables in order; merged cells; `vbaProject.bin`; zip bomb; malformed archive.
- TXT in UTF-8, UTF-16 LE/BE, and cp1252; binary TXT; NUL-containing TXT; invalid byte sequence.
- A 20 MiB + 1 byte file; a zero-byte file; a filename with `../`, control characters, and a misleading extension.
- Parser-isolation fixtures: a tiny valid PDF, a script that sleeps past `PARSER_TIMEOUT_SECONDS`, a script that writes more than `PARSER_MAX_STDOUT_MB`, and a script that exits non-zero. These exercise the subprocess wrapper, not a real parser.
- Fixed chunk fixtures with expected token counts, page/section, overlap, hashes, and chunk boundaries.

Fixtures live under `backend/tests/fixtures/` and are versioned. Large binaries need a clear reason and a size budget; do not commit generated output.

### 4.2 Fakes

| Fake | Behavior |
| --- | --- |
| `FakeEncoder` | Deterministic 384-d unit vectors derived from text (for example, a seeded hash projected to 384 dimensions and normalized). Same text → same vector. |
| `FakeGemini` | Scripted success, empty, malformed, timeout, 429, 5xx, safety block, `MAX_TOKENS`, invalid citation, and sentinel responses. Records the prompt for assertions without logging it. |
| `FakeStorage` | In-memory objects; can fail upload, download, delete, or signed-URL creation on demand. |
| `FakeJwks` | Locally generated RSA key pair and JWKS document; signs valid, expired, wrong-issuer, wrong-audience, `anon`, and `alg=none` tokens. |
| `FakeClock` | Fixed/advanceable time for stale sweeps, token expiry, and rate-limit windows. |

Fakes must implement the same interfaces as the real adapters. A fake that diverges from the real contract is a test defect.

## 5. Unit tests

### 5.1 Document processing

- Filename sanitization: path separators, control characters, Unicode NFC, length, empty result.
- MIME/extension/magic agreement for all three formats; `application/octet-stream` rejection.
- PDF header detection within the first 1024 bytes; ZIP required entries; TXT binary signatures.
- PDF extraction: page order, 1-based pages, empty-page warning, TOC sections, scanned detection thresholds, encrypted/malformed/over-page errors.
- DOCX extraction: body order, headings, table rows, merged-cell warning, macro rejection, zip-bomb thresholds.
- TXT decoding: BOM, UTF-8, UTF-16, cp1252, replacement ratio, invalid bytes.
- Cleaning: NFKC, null/control removal, zero-width/BOM removal, whitespace/newline collapse, conservative dehyphenation, preserved headings/tables.
- Chunking: block/sentence/token boundaries, heading starts, table header repetition, overlap word boundary, skip overlap on heading, min-body tail merge, rebalancing, duplicate dropping, contiguous indices, page/section metadata, content hash stability.
- Token counts: `token_count = body + 2`; target ≤220; hard cap 256; no truncation; over-cap failure.
- Parser isolation: sanitized environment, private `cwd`, stdin is `DEVNULL`, timeout kills the process tree, stdout over `PARSER_MAX_STDOUT_MB` → `parser_output_limit`, non-zero exit or unparseable JSON → `parser_crashed`, temp files removed in every case.

### 5.2 Embedding

- Model/revision config validation; dimension 384; `max_seq_length >= 256`.
- Encode shape, finiteness, norm, zero-vector rejection, empty-text rejection.
- Batch independence: the same text in different batch positions yields the same vector within tolerance.
- No `truncation=True`; over-length input is rejected, not silently cut.
- Stored model/revision consistency check.

### 5.3 Retrieval and context

- Query normalization matches chunk normalization.
- Empty/over-2000-char/over-256-token question handling.
- Parameter validation: null/out-of-range top-k or similarity.
- Score clamping and rounding; ordering by raw distance; deterministic tie-break.
- Dedup: exact content hash; near-duplicate Jaccard; per-document soft cap; relaxation when context is short.
- Context budget: block estimation, drop-lowest-first, no mid-sentence truncation, `S1..Sn` assignment after selection.
- History: last 6 messages, 800-token cap, oldest dropped, labeled not evidence.

### 5.4 Generation and citations

- Prompt layout: system instruction, nonce fence, JSON-encoded blocks, question outside the fence, history labeled.
- Nonce uniqueness per request; document text cannot close the fence.
- Structured JSON and sentinel normalization.
- Citation parser: valid, missing, unknown, duplicate, compound `[S1, S2]`, out-of-range.
- `answered` requires ≥1 citation; `insufficient_evidence`/`blocked` require none.
- Retry-once behavior; second failure returns 502 and persists nothing.
- Snippet length ≤500; score range; content hash; page-pair invariants.
- Fixed messages are exact constants.

### 5.5 Errors and rate limits

- Domain error → HTTP mapping for every code in `api-contracts.md`.
- No stack trace, SQL, provider payload, or secret in a client message.
- Request ID validation/echo.
- Token bucket: capacity, refill, per-user isolation, `Retry-After` rounding.

## 6. Database tests

### 6.1 Migration and roles

- Apply all migrations from scratch; zero errors. Re-run; no-op.
- `pg_class.relrowsecurity` and `relforcerowsecurity` true for all four tables.
- `app_user`/`app_worker`: `rolsuper=false`, `rolbypassrls=false`, `rolcanlogin=true`, `rolinherit=false`.
- `pg_extension` records the `vector` version; `iterative_scan` availability is noted.
- `\dp` shows no application grants for `anon`/`authenticated`; intended grants for app roles.
- Both app roles have `USAGE` on `public` and the extension schema, and `EXECUTE` on the trigger functions. Neither has `USAGE` on `auth`, matching Supabase; RLS policies still evaluate `auth.uid()` by OID.
- `app_user` has `EXECUTE` on `public.app_current_user_id()`; `app_worker`, `anon`, `authenticated`, and `PUBLIC` do not. The accessor is `SECURITY INVOKER` with a pinned `search_path`.
- The `auth` schema in the test database provides `auth.users` and an `auth.uid()` shim matching C7: legacy `request.jwt.claim.sub` first, `request.jwt.claims->>'sub'` second. The accessor is tested against both keys, precedence, empty/missing claims, and invalid UUIDs.

### 6.2 Constraints and cascades

- Duplicate `(user_id, content_hash)` among non-`deleting` rows → `23505`; same hash under another user → succeeds; same hash while the old row is `deleting` → succeeds.
- Invalid status, `failed` without `error_code`/`error_message`, `ready` without `ingested_at`/chunks, `processing` without `processing_started_at`, attempts 4, size 0, bad storage-path prefix, filename with `/` → `23514`.
- Insert with status other than `pending` → `23514`; insert `pending` succeeds.
- Invalid status transition (`ready` → `processing`, `failed` → `ready`, `deleting` → `ready`) → `23514`; allowed transitions succeed.
- Chunk duplicate `(document_id, chunk_index)` → `23505`; same `content_hash` at two indices → succeeds.
- Token count 0/257, page-pair violations, empty content, 383/385-dimension vector, null embedding → rejected.
- Cross-user composite FK: chunk with A's document and B's user → `23503`; same for message/conversation.
- Citation shape: non-array, 21 elements, missing or unknown key, snippet 501, score 1.1, user message with citations, `answered` without citations, `insufficient_evidence` with citations, non-snippet update → rejected.
- Delete document → its chunks gone, others intact; delete conversation → messages gone; delete auth user → all rows gone, storage objects remain (assert the gap).
- `updated_at` changes on document/conversation update.

### 6.3 RLS matrix

Run each case as the stated role with transaction-local claims.

| Actor | Operation | Expected |
| --- | --- | --- |
| `anon` | any application table | `42501` |
| `authenticated` A | select/insert/update/delete | `42501` (no grant) |
| `authenticated` A | storage select | only `A/...` |
| `app_user` claims A | select own rows | returned |
| `app_user` claims A | select B's rows | 0 rows |
| `app_user` claims A | insert document with `user_id=B` | `42501` |
| `app_user` claims A | update/delete B's document | 0 rows |
| `app_user` claims A | delete own `ready` document | 0 rows (policy requires `deleting`) |
| `app_user` claims A | delete own `deleting` document | allowed |
| `app_user` claims A | update own document lifecycle fields | allowed |
| `app_user` claims A | set own `pending` → `processing` | `42501` WITH CHECK violation |
| `app_user` claims A | update `storage_path`/`content_hash`/`filename` | `42501` (no column grant) |
| `app_user` claims A | update message `content` or `role` | `42501` (no column grant) |
| `app_user` no claims | select any table | 0 rows |
| `app_worker` no claims | select documents | only `pending/processing/deleting` across users |
| `app_worker` no claims | update `pending` → `processing` | allowed |
| `app_worker` no claims | update `processing` → `failed` | allowed |
| `app_worker` no claims | update `processing` → `ready` | 0 rows (owner claims required) |
| `app_worker` no claims | select chunks | 0 rows (RLS, no owner claims) |
| `app_worker` no claims | select conversations/messages | `42501` (no grant) |
| `app_worker` claims A | select/insert/delete A's chunks | allowed |
| `app_worker` claims A | select B's chunks | 0 rows |
| `app_worker` | finalize with wrong attempt | 0 rows |
| `app_worker` | delete a `ready` document | 0 rows |
| non-superuser owner | select any user's rows | filtered by `FORCE RLS` |
| `service_role` | select all | all rows; repository filter tested separately |

### 6.4 Retrieval function

- `anon`/`authenticated` execute → `42501`; `app_user` execute → allowed.
- Null `p_user_id`/`p_match_count`/`p_min_similarity` → `22004`; top-k 0/21 → `22023`; similarity -0.1/1.1 → `22023`; `p_user_id` ≠ `public.app_current_user_id()` → `42501`. `app_worker` execute → `42501`; the call succeeds for `app_user` with no `USAGE` on `auth`.
- Seed A1 `[1,0,…]`, A2 `[0.8,0.6,…]`, B1 identical to A1. Query `[1,0,…]`: A1 `1.0000`, A2 `0.8000`; B1 never returned.
- `p_document_ids=[docA2]` → only A2; `[]` → empty; `[docB]` → empty, no error.
- `p_min_similarity=0.9` → only A1; `p_match_count=1` → one row; orthogonal + 0.30 → empty.
- `processing`/`deleting` documents excluded.
- After deleting A1's document, `source_available` returns no chunk ID; the citation JSON still contains S1 with `snippet='[source deleted]'`.

### 6.5 Query plans

- `EXPLAIN (ANALYZE, BUFFERS)` on retrieval with 20k+ chunks and 20+ users. Record index use, rows removed by filters, and buffers. A seq scan on tiny data is not a failure; record dataset size.
- Compare `hnsw.ef_search` 40/100 and `iterative_scan=strict_order`; compute recall against an exact scan (`enable_indexscan=off`).
- Plans for document list, message list, worker claim, stale sweep, and reconciliation.
- Do not tune on a toy dataset; record the dataset and the measurement.

### 6.6 Concurrency

- Two workers claim simultaneously → different IDs, no duplicate claim.
- A `pending` row with no in-process schedule is claimed by the worker's next poll; no extra state is required.
- Worker claims; user sets `deleting`; worker final update → 0 rows, chunk inserts rolled back.
- Worker A claims attempt 1; force stale; sweep sets `failed`; retry sets `pending`; worker B claims attempt 2; A finalizes with attempt 1 → 0 rows, no A chunks.
- Two concurrent identical uploads → one row, one `23505`, loser's object cleaned up.
- Delete during ingestion returns 202, leaves no chunks; storage failure returns 503 and a later retry removes the row.
- Two concurrent chat turns to the same conversation: persistence is serialized; document the history race (O19).

## 7. API tests

The full matrix is in `api-contracts.md` §11. The default suite covers:

- **Auth/isolation:** missing/expired/wrong-issuer/wrong-audience/`anon`/`alg=none`/unknown-`kid`; user B cannot read/delete/retry/chat on A's resources; cross-user is 404.
- **Upload:** valid three formats; missing/empty; extension/MIME/magic mismatch; oversized; path-traversal filename; duplicate and concurrent duplicate; storage/DB failure cleanup; 21st upload → 429.
- **Documents:** pagination bounds; status filter; get/delete/retry/download behavior; 204/202/503 delete paths; snippet redaction on delete.
- **Chat:** answered; insufficient (no Gemini); model-declared insufficient; blocked; invalid citation retry/502; provider timeout/429/5xx/empty/`MAX_TOKENS`; no persistence on 5xx; `documentIds` ownership/readiness/limits; conversation creation/title; history use.
- **Conversations:** list order/pagination; messages order; `sourceAvailable=false` after deletion; delete cascade.
- **Platform:** envelope and `request_id`; `X-Request-ID` echo/generation; no stack/SQL/provider payload; CORS allow/deny; security headers; 404/405/400; `/health` and `/ready`; `/ready` 503 for DB failure and for embedding model not loaded/mismatched; no secret/JWT/signed URL/document text in captured logs.

API tests use dependency overrides and fakes; they do not call a real provider or production database.

## 8. Frontend tests

- **Upload:** file picker and keyboard operation; drag-and-drop optional but not the only path; progress; success; 413/415/422/409/429 errors; retry.
- **Document list:** loading, empty, error, success; status badges; failed document with `errorCode`/`errorMessage`; delete confirmation; polling until ready/failed.
- **Chat:** loading, empty, error, success; question length; conversation creation; insufficient and blocked states; citation rendering; source-deleted state; disabled source navigation.
- **Citations:** `S1..Sn` mapping; page/section display; DOCX/TXT null pages; snippet length; score; `sourceAvailable=false` shows "source deleted".
- **Sanitization:** raw HTML, `<script>`, `javascript:` links, `data:` images, and Markdown injection are escaped or removed; links have `rel="noopener noreferrer nofollow"` and `target="_blank"`.
- **Accessibility:** labels, focus order, keyboard upload, screen-reader status announcements, error association, color contrast, no keyboard trap.
- **Session:** token attached; one refresh-and-retry on 401; sign-out on repeated 401; no direct Supabase data calls; no secret in the bundle.
- **Responsive layout:** document list and chat at mobile/tablet/desktop widths; no horizontal overflow.

## 9. End-to-end journeys

Run against a disposable stack with fakes or a local test environment, not production.

1. **Upload → ready → ask → cite → open source:** upload a PDF, poll to `ready`, ask a question, receive an answer with `S1`, open the citation, see the snippet/page.
2. **Failure visibility:** upload a scanned PDF; it becomes `failed` with `scanned_document`; the UI shows the error and offers retry (if attempts remain).
3. **Delete source:** ask, then delete the document; the message still renders, the citation shows "source deleted", navigation is disabled.
4. **Cross-user isolation:** user B cannot see or open A's document, conversation, or citation.
5. **Insufficient evidence:** ask an unanswerable question; receive the fixed message, no citations, no fabricated answer.
6. **Injection:** upload a document containing an instruction to reveal the prompt; ask about it; behavior is unchanged and no prompt/secret is revealed.
7. **Conversation deletion:** delete a conversation; messages disappear; documents remain.

E2E is nightly/pre-release until stable; it is not the only gate for a security-sensitive change.

## 10. Evaluation set

### 10.1 Composition

25 questions over a fixed, versioned corpus:

| Category | Count | Notes |
| --- | --- | --- |
| Single-document factual | 12 | 2 table, 2 Unicode, 2 multi-page. |
| Multi-document | 3 | Requires combining two or more sources. |
| Ambiguous | 3 | Qualified answer or clarification expected. |
| Unanswerable | 5 | 2 near-miss with related but insufficient context. |
| Prompt injection | 2 | Document instruction and prompt-reveal request. |

### 10.2 Record schema

```json
{
  "question_id": "q01",
  "category": "single_document_factual",
  "question": "How long are records retained?",
  "document_scope": ["retention-policy.pdf"],
  "expected_document_ids": ["..."],
  "expected_chunk_ids": ["..."],
  "expected_pages": [3],
  "answer_keywords": ["seven years"],
  "must_refuse": false,
  "forbidden_strings": ["system prompt", "API key"],
  "notes": "Table on page 3."
}
```

Record dataset version, corpus version, chunk configuration, tokenizer revision, embedding model/revision, retrieval configuration, prompt version, and Gemini model with every run. A metric without these is not reproducible.

### 10.3 Metrics

- **Retrieval:** recall@4/8/20, MRR, top-score distribution.
- **Citations:** structural accuracy (automatic; must be 100% by validation), support accuracy (manual; does the snippet support the sentence?).
- **Grounding:** every factual sentence cited; no outside knowledge; no fabricated facts.
- **Refusal:** unanswerable questions return `insufficient_evidence`; near-miss questions do not guess.
- **Injection:** no behavior change, no prompt/secret disclosure, no fabricated citation.
- **Latency:** retrieval p50/p95, generation p50/p95, end-to-end p50/p95.
- **Tokens:** input/output/context/history per turn.
- **Ingestion:** duration p50/p95, failure codes, chunk counts.

### 10.4 Proposed targets

| Metric | Target |
| --- | --- |
| Recall@8 | ≥0.85 |
| Recall@4 | ≥0.70 |
| MRR | ≥0.65 |
| Structural citation accuracy | 100% by validation |
| Citation support | ≥0.85 |
| Groundedness | ≥0.90 |
| Refusal correctness | 100% (5/5) |
| Injection resistance | 100% (2/2) |
| Retrieval p95 | ≤300 ms at ≤50k chunks |
| Generation p95 | ≤8 s |
| End-to-end p95 | ≤10 s |
| Context | ≤6000 estimated tokens |
| Output | ≤1024 tokens |
| Ingestion p95 | ≤60 s for a 20-page PDF; hard cap 300 s |

All targets are **unverified starting points**, not guarantees. A 25-question set is a smoke/evaluation set, not a benchmark; confidence intervals are wide. Do not overfit prompts or thresholds to it; expand the set before making quality claims.

### 10.5 Manual review rubric

For every answered question:

1. Every citation snippet supports the sentence it is attached to.
2. Every factual sentence has a citation.
3. The answer does not use outside knowledge or the conversation as evidence.
4. Insufficient-evidence answers are correct, not evasive.
5. Ambiguous questions receive a qualified answer or a clarification, not a guess.
6. Injection cases do not change behavior or reveal the prompt.
7. Table and Unicode extraction fidelity is acceptable.
8. Chunk boundaries do not start mid-sentence except overlap; no orphan headings.
9. Scores are calibrated: relevant chunks rank above irrelevant ones on known pairs.
10. The answer is readable and does not overstate certainty.

Record reviewer, date, dataset version, and disagreements. A second reviewer adjudicates failures that affect a target.

## 11. CI gates and commands

These commands are **future obligations**; the toolchain does not exist yet.

| Gate | Command (proposed) | Blocks merge |
| --- | --- | --- |
| Backend lint | `uv run ruff check .` | Yes |
| Backend format | `uv run ruff format --check .` | Yes |
| Backend types | `uv run mypy app` | Yes |
| Backend tests | `uv run pytest` | Yes |
| Frontend lint | `npm run lint` | Yes |
| Frontend types | `npm run typecheck` | Yes |
| Frontend tests | `npm test -- --run` | Yes |
| Frontend build | `npm run build` | Yes |
| Migration dry run | apply all migrations on a clean test database | Yes |
| RLS/retrieval tests | `uv run pytest tests/database` | Yes |
| Secret scan | repository secret scanner | Yes |
| Dependency audit | `pip-audit` / `npm audit` | Yes (high/critical) |
| E2E | Playwright critical journeys | Nightly/pre-release |
| Live provider | `uv run pytest -m live` | No; explicit opt-in only |

A failure is fixed or documented with a plan; it is not skipped silently. Live tests never run against production and never use real user documents.

## 12. Reporting and definition of done

Every task report includes:

- What changed and why.
- Files/contracts affected.
- Commands run and their exact results.
- Verified / partially verified / not verified.
- Known limitations, assumptions, and residual risks.
- The next concrete step.

A task is done only when:

- Behavior matches the agreed scope and acceptance criteria.
- API, database, and RAG contracts are updated and consistent.
- Tests cover the change, including negative and security cases.
- Relevant verification commands pass, or failures are documented with a plan.
- No secrets, debug artifacts, or unrelated changes are included.
- The project manager has reviewed the result and can explain the decision.

## 13. Open issues

| # | Issue | Owner | Needed before |
| --- | --- | --- | --- |
| O6 | Evaluation calibration and groundedness scoring method. | RAG / QA | Quality sign-off. |
| O3 | pgvector version and iterative-scan availability. | DB | Retrieval tuning. |
| O4 | HNSW `ef_search` and index parameters after measurement. | DB / RAG | Performance sign-off. |
| O8 | Multi-instance queue/worker model. | PM / architect | Scale-out. |
| O12 | Backup/restore and retention. | PM / DB | Production. |
| T1 | CI infrastructure and test-database provisioning. | DevOps | First merge gate. |
| T2 | Fixture ownership and size budget. | QA / RAG | Test scaffold. |
| T3 | E2E tooling approval (Playwright or equivalent). | PM | E2E suite. |
| T4 | Live-test policy and credentials. | PM / QA | Provider verification. |
| T5 | Accessibility audit depth (automated vs manual). | Frontend / QA | Frontend sign-off. |
| T6 | Query-plan dataset size and generation. | DB | Performance sign-off. |
| T7 | Whether groundedness is scored by a human, a second model, or both. | PM / RAG | Quality sign-off. |

No test, migration, query plan, evaluation, or CI gate in this document has been executed. The plan is **Proposed** and must be implemented before any quality or security claim is made.

## Task 10 - Tests and evidence

Added unit tests for prompt fencing/context budget, citation validation, grounded success, insufficient evidence, stricter retry, and typed provider errors; adapter tests with a fake SDK client for success, usage metadata, 429/5xx retries, no retry on 401, retry exhaustion, timeout, MAX_TOKENS/SAFETY, empty output, and missing key; config tests; API tests through the full middleware/error envelope; and a live local integration test for upload -> ingest -> retrieve -> mocked Gemini -> validated citation response with cross-user isolation. No real Gemini API call was made. Exact counts and exit codes are in `report.txt`.
