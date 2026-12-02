# System Overview — Enterprise AI Knowledge Assistant

**Status: Proposed design — migration set locally verified, not deployed.**

- **Date:** 2026-11-28
- **Owner:** `rag-architect`
- **Audience:** project manager, backend, database, RAG, frontend, and QA/security specialists.
- **Companion:** `docs/architecture/architecture-decisions.md` (D1–D13). This overview describes the shape of the system; the decision record is authoritative for contracts and trade-offs.

## 1. Purpose and scope

The Enterprise AI Knowledge Assistant lets an authenticated user upload PDF, DOCX, and TXT documents, ask natural-language questions about them, and receive grounded answers with citations to the exact retrieved chunks. The system is a modular monolith: one React frontend, one FastAPI backend, Supabase for Auth/PostgreSQL/pgvector/Storage, local MiniLM embeddings, and the Gemini API for generation.

**In scope for v1:** authentication, upload and document management, bounded ingestion, local embeddings, cosine retrieval in pgvector, grounded generation, citation rendering, conversation history, deletion, error handling, rate limits, and an evaluation harness.

**Out of scope for v1:** anonymous access, direct browser access to application tables, hybrid search, reranking, query rewriting, caching, OCR, malware scanning, a queue, microservices, a separate vector database, local LLMs, fine-tuning, and a public parser sandbox.

## 2. Current state (Verified)

The repository inventory checked for this document contains only `AGENTS.md`, `opencode.json`, `.opencode/agents/*.md`, and `.opencode/skills/*/SKILL.md`. Before this task there was no `docs/`, `backend/`, `frontend/`, `supabase/`, test tree, migration, or application configuration. There is no running system to inspect.

**Verified:** the repository is in the configuration/documentation phase. **Not verified:** every runtime behavior, schema, policy, endpoint, RAG metric, and deployment claim in this document. Everything below is **Proposed** until code, migrations, and tests exist and the project manager accepts the evidence.

## 3. System context

```mermaid
flowchart LR
  U["User browser"] --> FE["React SPA<br/>TypeScript, Vite, Tailwind"]
  FE -->|"HTTPS JSON + multipart<br/>Bearer JWT"| API["FastAPI backend<br/>/api/v1"]
  FE -->|"Supabase Auth only"| AUTH["Supabase Auth"]
  API -->|"verify JWKS"| AUTH
  API -->|"app_user / app_worker<br/>SQL"| DB[("Supabase PostgreSQL<br/>pgvector")]
  API -->|"service role<br/>storage only"| ST[("Supabase Storage<br/>private documents")]
  API -->|"local inference"| EMB["MiniLM encoder<br/>all-MiniLM-L6-v2"]
  API -->|"HTTPS"| GEM["Gemini API"]
```

The browser never talks to PostgreSQL, Storage, or Gemini directly. It uses Supabase Auth to sign in and refresh a session, then sends the access token to the backend. The backend is the only component holding the Supabase secret key, the Gemini key, and database credentials.

## 4. Component view

```mermaid
flowchart TB
  subgraph FE["Frontend"]
    F1["Auth/session"]
    F2["Documents feature"]
    F3["Chat feature"]
    F4["API client"]
  end
  subgraph BE["FastAPI modular monolith"]
    R["Routes /api/v1"]
    D["Dependencies<br/>auth, DB, settings, rate limit"]
    S["Services<br/>documents, chat, deletion"]
    REPO["Repositories<br/>documents, chunks, conversations, messages"]
    subgraph RAG["RAG modules"]
      ING["Ingestion<br/>validate, extract, clean, chunk, embed"]
      RET["Retrieval<br/>query embed, match, select"]
      CTX["Context builder"]
      GEN["Generation<br/>prompt, Gemini adapter, citation validator"]
    end
    ADP["Adapters<br/>MiniLM, Gemini, Storage"]
  end
  DB[("Supabase PostgreSQL + pgvector")]
  ST[("Supabase Storage")]
  AU["Supabase Auth"]
  F4 --> R
  R --> D --> S
  S --> REPO --> DB
  S --> ING
  S --> RET --> REPO
  RET --> CTX --> GEN --> ADP
  ING --> ADP
  S --> ST
  D --> AU
```

## 5. Component responsibilities

| Component | Owns | Must not | Key contract |
| --- | --- | --- | --- |
| React frontend | Sign-in/session, document list and upload UX, chat and citation rendering, loading/empty/error states, Markdown sanitization. | Hold server secrets, query application tables directly, trust model output as HTML. | Calls `/api/v1` with `Authorization: Bearer <jwt>`; uses the Supabase publishable key only for Auth. |
| API routes | HTTP concerns: status codes, request/response models, pagination, error envelope, request ID, CORS, headers. | Contain business logic, SQL, prompt strings, or provider calls. | `/api/v1` camelCase JSON; errors `{error:{code,message,details,request_id}}`. |
| Dependencies | JWT verification, `AuthContext`, DB session/role selection, settings, rate limit. | Accept `user_id` from body/query/header. | `user_id = sub`; `app_user` for requests, `app_worker` for jobs. |
| Services | Use-case orchestration: upload, ingestion enqueue, retry, delete, chat, conversation lifecycle, ownership checks. | Issue raw SQL or call Gemini directly. | Repository and RAG adapter interfaces; domain errors mapped once. |
| Repositories | Parameterized SQL, transactions, claim/finalize, retrieval function call, persistence. | Decide authorization policy or HTTP status. | Explicit column lists; `set_config('request.jwt.claims', ..., true)` at transaction start. |
| RAG ingestion | Validation handoff, extraction, cleaning, chunking, embedding batches, metadata. | Write chunks outside the final fenced transaction. | `Chunk` records with `document_id`, `chunk_index`, `page_start`, `page_end`, `section`, `token_count`, `content_hash`, `embedding_model`, `embedding_revision`, `embedding`. |
| RAG retrieval | Query preprocessing/encoding, `match_document_chunks`, threshold/top-k handling, result ordering. | Filter after `LIMIT`, return another user's chunks, or call Gemini on weak evidence. | `p_user_id`, `p_document_ids`, `p_match_count` 1..20, `p_min_similarity` 0..1. |
| Context builder | Citation ID assignment, context ordering, token budget, history labeling, nonce fence. | Include unselected chunks or let history become evidence. | `ContextBlock[]` + `GenerationRequest`; context ≤6000 estimated tokens. |
| Generation | Grounded prompt, Gemini adapter, retry policy, citation validation, status normalization. | Invent citations, log content, use tools, or retry non-retryable errors. | `GenerationResult {status, answer, model, finish_reason, usage}`. |
| MiniLM adapter | Model/revision loading, tokenizer, normalized 384-d encoding, dimension/norm checks. | Download or load the model per request; truncate silently. | Same model/revision/preprocessing for ingestion and query. |
| Gemini adapter | Provider call, timeout/deadline, typed errors, usage/finish reason. | Expose SDK objects, key, or raw payloads to services or clients. | Narrow async interface; 30-second overall deadline. |
| Supabase Auth | Identity, JWT issuance, JWKS, refresh. | Store application authorization rules. | `iss`, `aud=authenticated`, `role=authenticated`, `sub` UUID. |
| PostgreSQL + pgvector | Tables, constraints, RLS, `match_document_chunks`, HNSW index, cascades. | Be bypassed by service-role user queries. | Four tables; `vector(384)`; cosine distance; owner policies. |
| Supabase Storage | Private original files, signed URLs. | Be publicly readable or client-writable. | Bucket `documents`; path `{user_id}/{document_id}/{uuid}.{ext}`. |

## 6. End-to-end ingestion flow

1. The browser sends `POST /api/v1/documents` as `multipart/form-data` with the Supabase access token.
2. The API verifies the JWT, applies the per-user upload rate limit, and streams the file to a private temp file while enforcing `MAX_UPLOAD_MB=20` and computing SHA-256.
3. The API validates filename/extension, declared MIME, magic or container signature, and the TXT binary sniff; it rejects a duplicate `(user_id, content_hash)` with `409 duplicate_document`.
4. The API uploads the original bytes to the private `documents` bucket at `{user_id}/{document_id}/{uuid}.{ext}` using the service role, then inserts a `documents` row in `pending` with `ingestion_attempts=0`.
5. The API schedules an in-process ingestion task and returns `201` with `status="pending"`. A scheduling failure is logged; the worker's 5-second pending poll claims it.
6. The worker claims one pending row with `FOR UPDATE SKIP LOCKED`, increments `ingestion_attempts`, sets `processing`, and records `processing_started_at`.
7. The worker downloads the object to a UUID temp file and runs extraction in an isolated parser subprocess with a sanitized environment, a 120-second timeout, a bounded stdout, and process-tree kill.
8. The worker cleans the extracted blocks, chunks them with the pinned MiniLM tokenizer, and embeds every chunk in batches of 32 with normalized 384-d vectors.
9. In one transaction, the worker sets `request.jwt.claims` to the document owner, deletes any existing chunks for the document, inserts all new chunks, and updates the document to `ready` only where `status='processing'` and `ingestion_attempts` still equals the claimed attempt. Zero updated rows roll the whole transaction back.
10. On a typed failure, the worker records `failed` with a safe `error_code`/`error_message`. On a crash, the 15-minute stale sweep marks the row `failed` with `ingestion_stalled`.
11. The browser polls `GET /api/v1/documents/{id}` until the document is `ready` or `failed`. Only `ready` documents participate in retrieval.

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant A as FastAPI API
  participant S as Supabase Storage
  participant D as PostgreSQL
  participant W as Ingestion worker
  participant P as Parser subprocess
  participant M as MiniLM
  B->>A: POST /documents (multipart + JWT)
  A->>A: verify JWT, rate limit, validate, hash
  A->>S: put object (service role)
  A->>D: insert documents (pending, attempts=0)
  A-->>B: 201 pending
  A->>W: schedule ingestion
  W->>D: claim pending -> processing (SKIP LOCKED)
  W->>S: download object
  W->>P: extract (sanitized env, timeout)
  P-->>W: blocks + warnings
  W->>W: clean, chunk
  W->>M: encode batches (384-d, normalized)
  M-->>W: vectors
  W->>D: transaction: owner claims, replace chunks, ready (fenced)
  alt failure
    W->>D: failed + error_code
  end
  B->>A: GET /documents/{id}
  A-->>B: status ready or failed
```

## 7. Question-answering flow

1. The browser sends `POST /api/v1/chat` with `{question, conversationId?, documentIds?}` and the access token.
2. The API verifies the JWT, applies the chat rate limit, validates the question (1–2000 characters, ≤256 encoded tokens), and checks conversation and document-filter ownership.
3. The API encodes the question with the same model, revision, normalization, and preprocessing used at ingestion.
4. The API calls `match_document_chunks(query_embedding, user_id, document_ids, match_count=8, min_similarity=0.30)` under `app_user` claims. The function filters owner, document owner, `status='ready'`, optional document IDs, and the similarity threshold before `LIMIT`.
5. The RAG layer deduplicates exact and near-duplicate chunks, orders by score, drops blocks that do not fit the 6000 estimated-token context budget, and assigns `S1..Sn` to the surviving blocks.
6. If no chunk survives, the API persists the user and assistant messages with `answer_status="insufficient_evidence"`, a fixed message, and no citations, and returns `200` without calling Gemini.
7. Otherwise the API builds a grounded prompt: a static system instruction, JSON-encoded context blocks inside a per-request nonce fence, bounded history labeled as conversation not evidence, and the question outside the fence.
8. Gemini returns a structured status plus answer, or a plain-text answer with the fixed sentinel. The adapter normalizes provider errors into typed failures.
9. The API validates every `[S<n>]` against the supplied blocks and every returned citation against a retrieved chunk. Invalid output is retried once with a stricter instruction; a second failure returns `502 generation_invalid_citation` and persists nothing.
10. On success, the API persists the conversation (if new), the user message, the assistant message, and `conversations.updated_at` in one transaction, then returns `200` with answer, status, citations, model, and usage.

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant A as FastAPI API
  participant D as PostgreSQL
  participant M as MiniLM
  participant G as Gemini
  B->>A: POST /chat (JWT)
  A->>A: verify JWT, rate limit, validate question
  A->>D: load conversation, history, document filters
  A->>M: encode question
  A->>D: match_document_chunks(user_id, top-k 8, min 0.30)
  D-->>A: ranked chunks or none
  alt no usable evidence
    A->>D: persist user + assistant (insufficient_evidence)
    A-->>B: 200 fixed message, no citations
  else evidence selected
    A->>A: dedupe, budget, assign S1..Sn, build prompt
    A->>G: grounded generation (30 s deadline)
    G-->>A: answer + citations
    A->>A: validate citations
    alt invalid citations
      A->>G: one stricter retry
      G-->>A: revised answer
      A->>A: validate again
      alt still invalid
        A-->>B: 502 generation_invalid_citation, nothing persisted
      end
    end
    A->>D: persist conversation + user + assistant
    A-->>B: 200 answer + citations
  end
```

## 8. Data ownership and trust boundaries

| Data | Owner | Stored where | Access path |
| --- | --- | --- | --- |
| Identity and session | Supabase Auth | Supabase Auth | Browser uses the publishable key for sign-in; backend verifies JWTs through JWKS. |
| Original documents | Uploading user | Private Storage bucket `documents` | Backend only, after ownership check; 60-second signed URL for download. |
| Document metadata and status | Uploading user | `documents` | Backend API; RLS owner policy. |
| Chunks and embeddings | Uploading user | `document_chunks` | Backend retrieval function; RLS owner policy; worker under owner claims. |
| Conversations and messages | Conversation owner | `conversations`, `messages` | Backend API; RLS owner policy. |
| Citation snapshots | Conversation owner | `messages.citations` JSONB | Returned with messages; snippets redacted on source deletion. |
| Prompts and raw model output | Not persisted | Backend memory | Never logged; only the validated answer is stored. |
| Service-role key, Gemini key, DB credentials | Operator | Backend environment/secret store | Server only; never in the browser, logs, prompts, or errors. |
| Access token | Browser session | Supabase JS browser storage | Sent as `Authorization: Bearer`; verified by the backend; never logged. |

**Trust boundaries.**

1. **Browser → backend.** All input is untrusted: multipart files, JSON, query parameters, headers. The backend validates shape, bounds, ownership, and content type. CORS is an explicit allowlist.
2. **Backend → PostgreSQL.** The connection is trusted, but the runtime roles are `NOSUPERUSER NOBYPASSRLS` and every transaction sets claims locally. The service role is not used for user-scoped queries.
3. **Backend → Storage.** The service role bypasses storage RLS, so the backend constructs and checks the `{user_id}/{document_id}/` prefix itself and never accepts a client-supplied path.
4. **Backend → Gemini.** Gemini is an external processor. Its output is untrusted: citations are validated, Markdown is sanitized, and document text is fenced as data. Provider retention and DPA are open decisions.
5. **Parser subprocess.** The file is untrusted. The subprocess has a sanitized environment, a timeout, and bounded output, but it is **not** a security sandbox; a parser exploit can reach the host user.
6. **Browser → Supabase Auth.** The browser holds only the public publishable key. It never receives the Supabase secret key, the Gemini key, or database credentials.

## 9. Deployment view for v1

```mermaid
flowchart TB
  subgraph Client["User device"]
    SPA["React SPA static build"]
  end
  subgraph App["Single backend instance"]
    API["Uvicorn / FastAPI"]
    WORK["In-process ingestion worker"]
    MODEL["MiniLM model in memory"]
  end
  subgraph Supabase["Supabase managed project"]
    AUTH["Auth"]
    PG[("PostgreSQL + pgvector")]
    STORE[("Storage: documents")]
  end
  GEM["Gemini API"]
  SPA -->|HTTPS| API
  SPA -->|Auth only| AUTH
  API -->|JWKS| AUTH
  API -->|app_user pool| PG
  WORK -->|app_worker pool| PG
  API -->|service role, storage only| STORE
  WORK -->|download original| STORE
  API --> MODEL
  API -->|HTTPS| GEM
```

- **One FastAPI process** serves the API and hosts the ingestion worker as a bounded background task or thread. The MiniLM model is loaded once during lifespan; the tokenizer is loaded from the same pinned revision.
- **Two database pools**: `app_user` for request transactions and `app_worker` for ingestion/reconciliation. Both set claims transaction-locally. The service role is used only for storage administration and migrations.
- **Supabase managed services** provide Auth, PostgreSQL/pgvector, and private Storage. No separate vector database, queue, broker, or cache is introduced in v1.
- **Static frontend** is built with Vite and served from any static host or CDN. It talks only to the backend API and Supabase Auth.
- **Single-instance limits.** In-process rate limits and the in-process worker are correct for one instance only. Multi-instance deployment requires a shared rate-limit store and a queue or leader election; that is an explicit future decision (O8, O14).

**Configuration ownership.** `AGENTS.md` §8 lists the core environment names. Each document owns the detailed validation for its area:

| Area | Owning document |
| --- | --- |
| API prefix, CORS, pagination, body limits, rate limits, security headers | `api-contracts.md` |
| JWT verification mode, JWKS, issuer/audience, leeway, session | `authentication-and-authorization.md` |
| Database URLs, pool sizes, roles, statement cache | `database-design.md` |
| Upload, extraction, DOCX archive, chunk, parser, ingestion bounds | `document-processing-contract.md` |
| Embedding model/revision/batch, retrieval top-k/similarity, context/output budgets, Gemini settings | `rag-pipeline.md` |
| Secret boundaries, logging redaction, CSP, residual risks | `security-design.md` |
| Test and evaluation configuration | `testing-and-evaluation-plan.md` |

`.env.example` must stay synchronized with the union of these names. No agent reads a real `.env` file.

These documents extend the `AGENTS.md` §8 list with names the detailed contracts require: `DATABASE_WORKER_URL`, the database pool settings in `database-design.md` §5.6, `SUPABASE_JWT_VERIFICATION_MODE`, `SUPABASE_JWT_ALGORITHMS`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWT_ISSUER`, `SUPABASE_JWT_LEEWAY_SECONDS`, `SUPABASE_JWKS_CACHE_TTL_SECONDS`, `SUPABASE_JWKS_MIN_REFRESH_INTERVAL_SECONDS`, `SUPABASE_JWKS_TIMEOUT_SECONDS`, `EMBEDDING_MODEL_REVISION`, `EMBEDDING_BATCH_SIZE`, the ingestion limits in `document-processing-contract.md` §6, `PARSER_MAX_STDOUT_MB`, and the context/generation settings in `rag-pipeline.md` §5.5. `AGENTS.md` §8 is a baseline, not an exhaustive list; it must be updated to match the union before implementation starts.

## 10. Key invariants

1. **Identity is derived, never supplied.** `user_id` comes only from the verified JWT `sub`; no body, query, or header can override it.
2. **No cross-user retrieval.** Retrieval filters `c.user_id`, `d.user_id`, and `d.status='ready'` before `LIMIT`, and the function refuses a `p_user_id` that differs from `public.app_current_user_id()`. The accessor is `SECURITY INVOKER` and needs no privilege on schema `auth` (ADR 0002).
3. **One embedding contract.** Ingestion and queries use the same model, revision, tokenizer, normalization, and 384 dimensions. A mismatch is a correctness bug, not a tuning issue.
4. **No silent truncation.** Every chunk is ≤256 encoded tokens; the target is ≤220; a candidate above 256 fails the document instead of being truncated.
5. **Citations are traceable data.** Every `[S<n>]` maps to a supplied context block; every returned citation maps to a retrieved chunk; snippets are server-built and ≤500 characters.
6. **Failures persist nothing.** Any chat 5xx leaves no conversation, user message, or assistant message. Insufficient evidence and safety blocks are successful 200 turns with fixed messages.
7. **Storage is private.** Objects are not public, no storage policy grants clients read or write access (ADR 0003), paths are never exposed, and downloads use 60-second attachment URLs.
8. **Secrets stay server-side.** The Supabase secret key, Gemini key, database credentials, and JWTs never appear in the browser bundle, logs, prompts, or error details.
9. **Ingestion is bounded and idempotent.** Upload, extraction, chunks, parser time, and ingest time have hard limits; the fenced final transaction prevents partial or duplicate chunks.
10. **RLS is forced.** All four application tables enable and force RLS; owner policies use `auth.uid()`; no policy uses `USING (true)` for user data.
11. **Deletion is privacy-forward.** Citation snippets are redacted when deletion begins, before storage work, and the row is removed only after the object is gone or reconciled.
12. **Errors are safe.** Clients receive stable codes and request IDs; stack traces, SQL, provider payloads, and secrets stay in server logs.

## 11. Non-goals and future work

**Non-goals for v1:** anonymous access, direct browser access to application tables, hybrid search, reranking, query rewriting, caching, OCR, malware scanning, a public parser sandbox, a queue or broker, microservices, a separate vector database, local LLMs, fine-tuning, streaming answers, multi-instance rate limiting, an audit-log pipeline, and a full observability stack.

**Future work, each requiring a new decision:** direct PostgREST SELECT as a read path (O15); re-ingestion of `ready` documents (O9); containerized parser sandbox and malware scanning (O10); account-deletion storage sweep (O11); backup/restore and retention (O12); provider DPA/region (O13); shared rate limiting and queue/worker model (O8, O14); chat idempotency key (O19); audit logging and observability (O7, O18); conversation rename/search; admin roles.

## 12. Current state and document map

**Verified:** the repository contains `AGENTS.md`, `opencode.json`, `.opencode/agents/*.md`, `.opencode/skills/*/SKILL.md`, the nine documents in `docs/architecture/`, the decision records in `docs/adr/`, the eight forward-only migrations in `supabase/migrations/`, and a `backend/` FastAPI application with a PostgreSQL connection layer and `/health` and `/ready`. There is no `frontend/`, no authentication, ingestion, embedding, Gemini, or RAG code, and no running service. The migration set has been executed only in a disposable local PostgreSQL cluster; it has not been applied to Supabase.

**Not verified on the project:** every deployed schema, policy, endpoint, metric, and deployment claim in these documents. Read-only checks C1–C7 ran against Supabase and the local migration set passed 98 assertions, but no migration has been applied to the project and no API, model, or Gemini call has run. Behavior remains **Proposed** until deployed and verified.

| Document | Owns |
| --- | --- |
| `system-overview.md` | System shape, components, flows, trust boundaries, deployment, invariants. |
| `architecture-decisions.md` | Binding D1–D13 decisions, P0 resolution, disagreements, residual and open decisions. |
| `rag-pipeline.md` | Ingestion and query stage contracts, chunking/embedding/retrieval/generation, citations, lifecycle, evaluation hooks. |
| `database-design.md` | ERD, tables, DDL, constraints, indexes, roles, grants, RLS, retrieval function, migrations, DB tests. |
| `api-contracts.md` | Endpoints, request/response schemas, status codes, error catalog, pagination, rate limits, headers. |
| `authentication-and-authorization.md` | JWT verification, JWKS, claims, session, 401/404 behavior, DB claims propagation, authorization matrix. |
| `document-processing-contract.md` | Upload validation, per-format extraction, cleaning, chunking, limits, parser isolation, fixtures. |
| `security-design.md` | Threat model, P0 controls, prompt injection, XSS/CSP, secrets, logging, residual risks, security tests. |
| `testing-and-evaluation-plan.md` | Test levels, fixtures, RLS/concurrency/API/frontend/E2E matrices, golden set, metrics, CI gates. |

If two documents disagree, `architecture-decisions.md` wins until a new ADR entry changes it. If a document conflicts with `AGENTS.md`, the conflict must be recorded and escalated to the project manager rather than resolved silently.

