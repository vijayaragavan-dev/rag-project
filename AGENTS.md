# Enterprise AI Knowledge Assistant — Project Instructions

These instructions apply to every agent and human contributor in this repository. Read this file before acting. If an instruction here conflicts with an explicit decision from the user, the user's decision wins; record the conflict and ask before changing architecture.

## 1. Project overview

The Enterprise AI Knowledge Assistant is a production-oriented Retrieval-Augmented Generation (RAG) application. Users upload PDF, DOCX, and TXT documents, ask natural-language questions about them, and receive grounded answers with citations to the source material.

Core user capabilities:

- Upload and manage documents.
- Extract, clean, and chunk document content.
- Generate embeddings and store them in Supabase PostgreSQL with pgvector.
- Retrieve relevant chunks with semantic search.
- Generate grounded answers through the Gemini API.
- Display source citations and document references.
- Keep conversation history and manage uploaded documents.

The system must remain understandable, testable, and deployable by a small team. Prefer a modular monolith over distributed infrastructure until measurements prove otherwise.

## 2. Current phase

The repository contains project instructions, OpenCode agent definitions, skills, configuration, the nine finalized architecture documents in `docs/architecture/`, and a FastAPI backend in `backend/` with a PostgreSQL connection layer. The architecture documents are the design baseline. They remain **Proposed**: no migration or query has been executed against Supabase, and most runtime behavior is still unimplemented.

Implementation is gated by explicit milestone authorization from the user. The active database milestone is **Milestone 1 — Database Foundation**: preflight is complete, the execution plan is `docs/milestone-1-database-foundation-plan.md`, and the eight migrations are authored and locally verified in a disposable PostgreSQL/pgvector instance. Nothing has been applied to Supabase: no table, role, bucket, or policy exists there.

On 2026-12-01 the user explicitly authorized **Task 1 — Backend Foundation**, outside the Milestone 1 sequence. `backend/` gained the application shell: validated settings, structured logging, request-ID and security headers, the standard error envelope, and `GET /health`, with 67 local tests. That authorization covered the shell only.

On the same date the user authorized **Task 2 — PostgreSQL Database Integration Foundation**. `backend/` now also contains a centralized SQLAlchemy async/asyncpg connection layer (Core only, no ORM models), validated database settings, connection and transaction dependencies for future routes, and `GET /ready`, which runs `SELECT 1`. The suite has 182 offline tests plus 3 opt-in live tests against a disposable PostgreSQL instance. No authentication, Storage, upload, ingestion, embedding, Gemini, or RAG code exists, no data-access repository exists, and no migration has been applied. These authorizations cover those two tasks only.

Do not add authentication, document ingestion, RAG, or frontend scaffolding, and do not create or apply database migrations, until the user authorizes the milestone that owns that work. A plan or preflight document may be created when assigned.

## 3. Technology stack

Use this stack unless the user approves a change.

| Layer | Technology |
| --- | --- |
| Frontend | React, TypeScript, Vite, Tailwind CSS |
| Backend | Python 3.12+, FastAPI, Pydantic v2 |
| AI generation | Google Gemini API through an API key |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions, local inference) |
| Document processing | PyMuPDF for PDF, `python-docx` for DOCX, standard-library decoding for TXT |
| Database | Supabase PostgreSQL with pgvector |
| File storage | Supabase Storage |
| Auth | Supabase Auth (JWT), when authentication is implemented |
| Development | Git, GitHub, environment variables, Docker where it adds value |

Initial constraints:

- Use the Gemini API with an API key. Do not introduce Ollama, local LLMs, fine-tuning, model serving, or GPU infrastructure in the initial implementation.
- `all-MiniLM-L6-v2` has a 256-token maximum sequence length. Keep chunks below that limit (target 200-250 tokens with 40-50 tokens of overlap) or the model will silently truncate them.
- Do not add LangChain, LlamaIndex, Haystack, or another RAG framework. The pipeline is small enough to implement directly and must remain debuggable.
- Do not add a separate vector database. pgvector in Supabase is the vector store.
- Do not add microservices, message brokers, Kubernetes, or a multi-agent runtime for the application itself.
- Add infrastructure only after a measured requirement and an explicit decision recorded by the project manager.

## 3.1 Approved dependencies

Only these direct dependencies are approved for Milestone 1 and the milestones that follow it. Adding another requires the §14 justification and project-manager approval. Exact versions are resolved and locked at first install (`uv.lock`, `package-lock.json`); this table approves packages and purpose, not version numbers.

| Group | Package | Purpose | Why approved |
| --- | --- | --- | --- |
| Backend runtime | `fastapi` | HTTP API, OpenAPI, dependency injection | Approved stack; smallest fit for typed REST. |
| Backend runtime | `uvicorn` | ASGI server | Standard FastAPI server; no extra process manager in v1. |
| Backend runtime | `pydantic`, `pydantic-settings` | Schemas and validated settings | Required by the stack; one settings source. |
| Backend runtime | `sqlalchemy[asyncio]` | Async engine, transactions, pooling | Needed for explicit transaction-scoped claims and bounded pools. |
| Backend runtime | `asyncpg` | PostgreSQL driver | Supports `statement_cache_size=0` for transaction-mode pooling. |
| Backend runtime | `PyJWT[crypto]` | JWT verification | Pinned algorithms, JWKS, no framework. |
| Backend runtime | `httpx` | JWKS and Gemini HTTP calls | One async HTTP client instead of two. |
| Backend runtime | `python-multipart` | Multipart upload parsing | Required by FastAPI for `multipart/form-data`. |
| Backend runtime | `PyMuPDF` | PDF text and page extraction | Approved stack. |
| Backend runtime | `python-docx` | DOCX body/heading/table extraction | Approved stack. |
| Backend runtime | `sentence-transformers` | Local MiniLM embeddings | Approved embedding model; keeps text local. |
| Backend runtime | `torch` (CPU wheel) | Inference runtime for MiniLM | Required by `sentence-transformers`; CPU-only, no GPU. |
| Backend runtime | `google-genai` | Gemini API client | Official current SDK; replaces the deprecated `google-generativeai`. |
| Backend runtime | `numpy` | Vector validation and normalization | Explicit dependency of the embedding stage. |
| Backend dev | `pytest`, `pytest-asyncio` | Unit/integration/API tests | Standard, deterministic test runner. |
| Backend dev | `respx` | Mock `httpx` (JWKS, Gemini) | No real network in tests. |
| Backend dev | `ruff`, `mypy` | Lint/format and type check | Required CI gates. |
| Frontend runtime | `react`, `react-dom` | UI | Approved stack. |
| Frontend runtime | `@supabase/supabase-js` | Supabase Auth only | One auth client; no direct data access. |
| Frontend runtime | `react-markdown`, `rehype-sanitize` | Sanitized answer rendering | No raw HTML; sanitizer is mandatory. |
| Frontend dev | `vite`, `@vitejs/plugin-react`, `typescript` | Build and typecheck | Approved stack, strict TypeScript. |
| Frontend dev | `tailwindcss` + Vite/PostCSS integration | Styling | Approved stack. |
| Frontend dev | `vitest`, `jsdom`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom` | Component/state tests | Deterministic, accessible-query testing. |
| Frontend dev | `eslint`, `typescript-eslint`, `eslint-plugin-react-hooks` | Lint gate | Required CI gate. |

Explicitly not approved: LangChain, LlamaIndex, Haystack, any RAG framework, a separate vector database, Celery/RabbitMQ/Redis, a queue service, a state-management library, a component library, an ORM other than SQLAlchemy, `google-generativeai` (deprecated), GPU/torch CUDA builds, and any dependency that duplicates one above.

## 4. Architecture principles

1. **Modular monolith.** One FastAPI backend and one React frontend. Separate modules by responsibility, not by network boundary.
2. **Explicit contracts.** API schemas, database columns, and RAG stage inputs/outputs are contracts. Change them deliberately and update every consumer.
3. **Layered backend.** Routes handle HTTP concerns, services hold use-case logic, repositories handle persistence, and RAG modules handle ingestion/retrieval/generation. Do not put business logic in route handlers.
4. **Single source of truth.** Configuration comes from validated environment settings. Embedding model, dimension, chunk sizes, retrieval limits, and Gemini model are configuration, not scattered constants.
5. **Deterministic stages.** Extraction, cleaning, chunking, and embedding should be pure or nearly pure functions with testable inputs and outputs. External calls belong at the edges.
6. **Grounding over fluency.** Answers must be based on retrieved context. When evidence is insufficient, the system says so instead of guessing.
7. **Citations are data, not decoration.** Every citation must map to a real retrieved chunk with document, page/section, and chunk metadata.
8. **User isolation by default.** Every document, chunk, conversation, and message belongs to a user. Enforce ownership in the database with Row Level Security and again in backend authorization checks.
9. **Fail visibly and safely.** Surface actionable errors to users, log structured diagnostics without secrets or raw document content, and never silently drop failed ingestion work.
10. **Simple first, measured later.** Start with fixed chunking, cosine similarity, top-k retrieval, and a grounded Gemini prompt. Add hybrid search, reranking, query rewriting, or caching only when evaluation shows a concrete gap.

## 5. End-to-end data flow

Ingestion:

```text
Upload -> validate file -> store original -> extract text + metadata
       -> clean -> chunk -> embed -> persist chunks + vectors
       -> mark document ready or failed
```

Question answering:

```text
Question -> embed query -> semantic search in pgvector
         -> filter by user/document -> select and order context
         -> build grounded prompt -> Gemini -> validate citations
         -> return answer + citations + conversation metadata
```

The ingestion and query paths must use the same embedding model, preprocessing rules, and vector dimension. A mismatch is a correctness bug, not a tuning issue.

## 6. Planned repository layout

This is the target structure. Create only the directories needed for the task at hand.

```text
backend/
  app/
    main.py
    api/
      deps.py
      routes/
    core/
      config.py
      errors.py
      logging.py
    db/
      client.py
      repositories/
    schemas/
    services/
    rag/
      ingestion/
      chunking/
      embeddings/
      retrieval/
      generation/
      prompts/
      evaluation/
  tests/
    unit/
    integration/
    fixtures/
  pyproject.toml
  .env.example
frontend/
  src/
    api/
    components/
    features/
      documents/
      chat/
    hooks/
    lib/
    types/
    App.tsx
    main.tsx
  package.json
  .env.example
supabase/
  migrations/
  seed.sql
docs/
  architecture/
  adr/
  api/
scripts/
```

Rules:

- Keep domain code inside its feature/module. Cross-domain behavior goes through a service or an explicit interface.
- Tests mirror the application structure. Shared fixtures live in `backend/tests/fixtures/`.
- Do not create a generic `utils/` dumping ground. Name utilities for what they do.
- Do not commit generated output, virtual environments, `node_modules`, coverage, or build artifacts.

## 7. Coding standards

### Python

- Use type hints on public functions and methods.
- Use Pydantic v2 models for request/response schemas and settings. Do not use untyped dictionaries at API boundaries.
- Prefer `async def` for I/O-bound route handlers. Do not block the event loop with CPU-heavy embedding or parsing work; run it in a thread pool or a bounded worker.
- Keep functions small and single-purpose. A function that extracts, chunks, and embeds is three functions.
- Raise domain-specific exceptions and translate them to HTTP responses in one place. Do not scatter `HTTPException` through services.
- Log structured events with request IDs, document IDs, stage names, durations, and counts. Never log API keys, JWTs, raw document text, or full prompts.
- Use `ruff` for linting/formatting and `mypy` for type checking once the backend toolchain is created.
- Avoid mutable global state. Load the embedding model once through an application lifespan or a cached provider.

### TypeScript / React

- Enable TypeScript `strict` mode. Do not use `any`; use `unknown` plus narrowing when necessary.
- Use function components and hooks. Keep components focused on rendering; move data fetching and complex state into hooks or feature modules.
- Type every API response and request. Keep shared API types in `frontend/src/types/` or generated from the OpenAPI schema.
- Every data-driven screen must implement loading, empty, error, and success states.
- Use semantic HTML and accessible interactions. Upload must work with keyboard and screen readers, not only drag-and-drop.
- Sanitize rendered Markdown and citation content. Never pass untrusted document text to `dangerouslySetInnerHTML` without a sanitizer.
- Use Tailwind tokens/classes consistently. Avoid one-off CSS unless Tailwind cannot express the requirement.

### General

- Comments explain why, not what. Remove commented-out code.
- Do not leave placeholder implementations that look complete. Mark unfinished work explicitly and keep it out of production paths.
- Do not silently swallow exceptions. Handle, translate, or re-raise with context.
- Keep naming consistent: `snake_case` for Python, `camelCase` for TypeScript values, `PascalCase` for React components and Python classes, `kebab-case` for skill IDs and agent IDs.

## 8. Environment variables and secret handling

### Absolute rules

- Never commit `.env`, `.env.local`, `.env.production`, or any file containing real credentials.
- Never read, print, log, or paste the contents of a real `.env` file. Agents may read `.env.example`.
- Never put `SUPABASE_SECRET_KEY` (the service-role-equivalent secret key) or `GEMINI_API_KEY` in frontend code or in any `VITE_*` variable. `VITE_*` values are public at build time.
- Never invent credentials or assume Supabase/Gemini access exists. If credentials are missing, implement against interfaces/fakes and state what remains unverified.
- Never include secrets in prompts sent to an LLM, error messages, screenshots, or commit messages.

### Backend environment variables

Use `.env.example` with names and descriptions only. This is the backend union; each architecture document owns the detailed validation of its area.

```text
# Application
APP_ENV=development
LOG_LEVEL=INFO
LOG_FORMAT=json
API_V1_PREFIX=/api/v1
ENABLE_API_DOCS=true
CORS_ORIGINS=http://localhost:5173
CORS_ALLOW_CREDENTIALS=false
SECURITY_HEADERS_ENABLED=true
HSTS_ENABLED=false
HSTS_MAX_AGE_SECONDS=31536000
MAX_JSON_BODY_BYTES=1048576
REQUEST_ID_HEADER=X-Request-ID
RATE_LIMIT_ENABLED=true
RATE_LIMIT_UPLOAD_PER_HOUR=20
RATE_LIMIT_CHAT_PER_MINUTE=10
MAX_DOCUMENT_FILTER_IDS=20
CHAT_REQUEST_TIMEOUT_SECONDS=60

# Supabase and auth
SUPABASE_URL=
SUPABASE_SECRET_KEY=
SUPABASE_JWT_VERIFICATION_MODE=jwks
SUPABASE_JWT_ALGORITHMS=ES256,RS256
SUPABASE_JWT_AUDIENCE=authenticated
SUPABASE_JWT_ISSUER=
SUPABASE_JWT_LEEWAY_SECONDS=60
SUPABASE_JWT_SECRET=
ALLOW_LEGACY_HS256=false
SUPABASE_JWKS_CACHE_TTL_SECONDS=3600
SUPABASE_JWKS_MIN_REFRESH_INTERVAL_SECONDS=30
SUPABASE_JWKS_TIMEOUT_SECONDS=5
SIGNED_URL_TTL_SECONDS=60

# Database
DATABASE_URL=
DATABASE_WORKER_URL=
DATABASE_POOL_SIZE=5
DATABASE_MAX_OVERFLOW=5
DATABASE_POOL_TIMEOUT_SECONDS=10
DATABASE_POOL_RECYCLE_SECONDS=1800
DATABASE_STATEMENT_CACHE_SIZE=0
DATABASE_COMMAND_TIMEOUT_SECONDS=10
DATABASE_CONNECT_TIMEOUT_SECONDS=5
DATABASE_READY_TIMEOUT_SECONDS=2
DATABASE_WORKER_POOL_SIZE=2

# Upload and ingestion
MAX_UPLOAD_MB=20
MAX_PDF_PAGES=300
MAX_EXTRACTED_CHARS=1000000
MAX_CHUNKS_PER_DOCUMENT=2000
MAX_INGEST_SECONDS=300
MAX_DOCX_UNCOMPRESSED_MB=100
MAX_DOCX_COMPRESSION_RATIO=100
MAX_DOCX_ENTRIES=10000
PARSER_TIMEOUT_SECONDS=120
PARSER_MAX_STDOUT_MB=8
MAX_INGESTION_ATTEMPTS=3
STALE_INGESTION_MINUTES=15

# Embeddings, chunking, retrieval, generation
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
EMBEDDING_MODEL_REVISION=1110a243fdf4706b3f48f1d95db1a4f5529b4d41
EMBEDDING_DIMENSION=384
EMBEDDING_BATCH_SIZE=32
CHUNK_SIZE_TOKENS=220
CHUNK_OVERLAP_TOKENS=40
CHUNK_HARD_CAP_TOKENS=256
CHUNK_MIN_BODY_TOKENS=20
MAX_QUESTION_CHARS=2000
MAX_QUESTION_TOKENS=256
RETRIEVAL_TOP_K=8
RETRIEVAL_MIN_SIMILARITY=0.30
HNSW_EF_SEARCH=100
CONTEXT_MAX_TOKENS=6000
MIN_CONTEXT_TOKENS=40
MAX_CONTEXT_CHUNKS_PER_DOCUMENT=4
DEDUPE_JACCARD_THRESHOLD=0.90
CHAT_HISTORY_MESSAGES=6
CHAT_HISTORY_MAX_TOKENS=800
MAX_OUTPUT_TOKENS=1024
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.8-flash
GEMINI_TEMPERATURE=0.2
GEMINI_TIMEOUT_SECONDS=30
MAX_CITATIONS=20
MAX_CITATION_SNIPPET_CHARS=500
```

Notes:

- `SUPABASE_SECRET_KEY` is the Supabase secret key (`sb_secret_...`) or a legacy `service_role` JWT. It is server-only, bypasses RLS, and is used only for Storage administration after an ownership check. It must never reach the browser.
- `SUPABASE_PUBLISHABLE_KEY` is frontend-only and is not read by the backend. See the frontend section.
- Supabase is deprecating the legacy `anon` and `service_role` keys in early 2027. The new names are `SUPABASE_PUBLISHABLE_KEY` (`sb_publishable_...`) and `SUPABASE_SECRET_KEY` (`sb_secret_...`). Do not introduce a new use of the legacy names.
- `DATABASE_URL` and `DATABASE_WORKER_URL` contain passwords. Treat both as secrets. They must not resolve to the same role.
- `SUPABASE_JWT_ISSUER` may be left empty only when it can be derived as `{SUPABASE_URL}/auth/v1`; production must set it explicitly.
- `SUPABASE_JWT_SECRET` is required only when `SUPABASE_JWT_VERIFICATION_MODE=hs256`; it must be at least 32 characters and `ALLOW_LEGACY_HS256=true`.
- `GEMINI_MODEL` must be set to a model actually available to the configured API key. Verify it with the provider's model list before the first call; do not hardcode an unverified model ID in code.
- `EMBEDDING_MODEL_REVISION` is pinned. Changing it changes the embedding space and requires re-embedding plus an ADR.
- `RETRIEVAL_MIN_SIMILARITY` is a starting value, not a universal truth. Tune it with the evaluation set.
- `MAX_INGESTION_ATTEMPTS=3` and `STALE_INGESTION_MINUTES=15` are fixed by the database checks and sweep SQL; do not raise them without a migration.

### Frontend environment variables

```text
VITE_API_BASE_URL=http://localhost:8000
VITE_SUPABASE_URL=
VITE_SUPABASE_PUBLISHABLE_KEY=
```

The frontend may use the Supabase URL and publishable key for Auth only, plus a user session. It must never receive `SUPABASE_SECRET_KEY`, `GEMINI_API_KEY`, `DATABASE_URL`, `DATABASE_WORKER_URL`, or `SUPABASE_JWT_SECRET`. Any `VITE_*` value is public at build time.

### Validation

- Validate settings at startup with Pydantic Settings. Fail fast with a clear message naming the missing variable, without printing its value.
- Keep `.env.example` synchronized with the settings model.
- If a secret is accidentally exposed, stop, report it, rotate it, and remove it from history. Do not continue as if nothing happened.

## 9. Database conventions

- Supabase PostgreSQL is the only application database. pgvector is the vector store.
- Migrations live in `supabase/migrations/` with timestamped, descriptive filenames. Never edit a migration that has been applied to a shared environment. Add a new forward migration.
- Use UUID primary keys (`gen_random_uuid()`), `timestamptz` timestamps, and `created_at`/`updated_at` on mutable tables.
- Use plural `snake_case` table names and singular `snake_case` column names. Foreign keys use `<entity>_id`.
- Enable Row Level Security on every user-owned table. Policies must use `auth.uid()` and must not use `using (true)` for user data.
- Denormalize `user_id` onto `document_chunks` and `messages` where it makes RLS and query performance simpler, and keep it consistent with the parent row.
- Vector columns use `vector(384)` for `all-MiniLM-L6-v2`. Use cosine distance (`<=>`) and an HNSW index with `vector_cosine_ops`.
- Normalize embeddings before storage. Do not mix normalized and unnormalized vectors.
- Store chunk metadata needed for citations: `document_id`, `chunk_index`, `page_start`, `page_end`, `section`, `token_count`, `content_hash`, and a `metadata jsonb` for extensibility.
- Use `on delete cascade` from documents to chunks and from conversations to messages. Deleting a document must not leave orphaned chunks or storage objects.
- Use parameterized SQL. Never interpolate user input into SQL strings.
- Use transactions for multi-step writes (document row + chunks + status update).
- Prefer explicit column lists over `select *` in application queries.
- For vector search, apply ownership/document filters before limiting results, and verify the query plan with `EXPLAIN (ANALYZE, BUFFERS)` on realistic data.
- Service-role access bypasses RLS. Any backend path using the service role must still filter by the authenticated user's ID.

The initial schema is expected to include `documents`, `document_chunks`, `conversations`, and `messages`. The `database-specialist` owns the final DDL and RLS policies.

## 10. API conventions

- Base path: `/api/v1`.
- Resources are plural nouns: `/documents`, `/conversations`, `/chat`.
- Use standard HTTP methods and status codes: `200`, `201`, `204`, `400`, `401`, `403`, `404`, `409`, `413`, `415`, `422`, `429`, `500`.
- Request and response bodies are JSON, except multipart uploads. Every endpoint declares Pydantic request/response models.
- Error envelope:

```json
{
  "error": {
    "code": "document_not_found",
    "message": "The requested document does not exist.",
    "details": null,
    "request_id": "..."
  }
}
```

- Do not return stack traces, SQL errors, provider errors, or secret values to clients.
- Upload endpoints accept `multipart/form-data`, validate extension, MIME type, magic bytes, and size, and return `413` or `415` with an actionable message.
- Pagination uses `limit` and `offset` with a hard maximum (for example, 100). Do not return unbounded lists.
- Chat responses include the answer, citations, conversation ID, and message IDs. A citation includes at least `document_id`, `chunk_id`, `document_name`, `page_start`, `page_end`, `section`, `snippet`, and `score`.
- Authentication uses the Supabase JWT. The backend derives the user ID from the verified token, never from a request body or query parameter.
- CORS uses an explicit allowlist from `CORS_ORIGINS`. Do not combine wildcard origins with credentials.
- Long-running ingestion may use FastAPI background tasks initially. Expose document status so the frontend can poll. Do not add a queue until scale or reliability requires it.
- OpenAPI is the API contract. Keep route summaries, response models, and error responses accurate.

## 11. Testing expectations

- Every behavior change needs a test at the lowest useful level. Bug fixes need a regression test.
- Backend unit tests cover extraction, cleaning, chunking, embedding adapters, prompt construction, citation validation, and error mapping.
- Backend integration tests cover upload -> ingest -> store -> retrieve with a test database and fake embeddings/Gemini where appropriate.
- API tests cover success, validation failures, unauthorized access, missing resources, and upload limits.
- Database tests cover migrations, constraints, cascades, and RLS with anon/authenticated users. A cross-user read must fail.
- Frontend tests cover critical components and states: upload progress/errors, empty document list, chat loading/error, citation rendering.
- Do not call the real Gemini API or production Supabase in the default test suite. Mark live tests and skip them unless explicitly enabled.
- Tests must be deterministic. Use fixed fixtures, fake encoders, and seeded data. Do not depend on network access or model downloads in unit tests.
- Before claiming a task is complete, run the relevant commands and report exact results. "It should work" is not verification.
- Minimum verification for a full-stack change: backend tests, frontend typecheck/lint/build, migration dry run, and one manual end-to-end smoke test.

## 12. Git practices

- Make small, focused commits with imperative messages, for example `feat: add document upload endpoint` or `fix: reject oversized PDFs`.
- Use conventional prefixes: `feat`, `fix`, `refactor`, `test`, `docs`, `chore`, `perf`, `security`.
- Work on a branch for non-trivial changes. Do not commit directly to `main` once the repository is shared.
- Never commit `.env` files, credentials, `node_modules`, `.venv`, `__pycache__`, build output, coverage, or large test documents without a clear reason.
- Commit lockfiles (`package-lock.json`, `uv.lock`) once dependency management exists.
- Do not force-push shared branches or rewrite published history.
- A pull request describes the problem, the change, the tests run, and any remaining risk. Link the relevant issue when one exists.
- Do not mix unrelated refactoring with a feature or fix.

## 13. Agent delegation rules

The `rag-project-manager` is the default primary agent and owns the final result. Specialists are subagents with narrow scopes.

| Work | Agent |
| --- | --- |
| Architecture, component boundaries, API/RAG design, ADRs, technical decisions | `rag-architect` |
| FastAPI, Pydantic, REST endpoints, auth integration, backend errors and structure | `backend-specialist` |
| Ingestion, extraction, cleaning, chunking, embeddings, retrieval, context, Gemini, citations, RAG evaluation | `rag-specialist` |
| Supabase schema, pgvector, SQL, migrations, indexes, RLS, query performance | `database-specialist` |
| React, TypeScript, Tailwind, upload UI, chat UI, API integration, UI states | `frontend-specialist` |
| Code review, tests, auth/upload/SQL/API security, secrets, dependencies, regression | `qa-security-reviewer` (read-only) |

Delegation rules:

- The project manager must understand the task before delegating. Do not delegate an unclarified requirement.
- Every delegation includes a brief: objective, scope, files/areas, constraints, acceptance criteria, verification command, and dependencies.
- Specialists must stay inside their domain. If a task crosses domains, the project manager splits it or asks the architect to define the contract first.
- Specialists must not launch other subagents. They report back to the project manager.
- The project manager reviews every specialist output before accepting it: diff, contract compliance, tests, security, scope, and consistency with this file.
- The QA/security reviewer is read-only by default. It may run tests and read files but must not modify application code without explicit authorization. If remediation is authorized, the project manager assigns it to the owning specialist or explicitly changes the reviewer's scope.
- No agent may add a dependency, change the technology stack, or introduce new infrastructure without project-manager approval and a recorded reason.
- No agent may read `.env` files, print secrets, or assume credentials exist.
- If two agents disagree on a contract, the project manager decides after consulting the architect. The decision is recorded in an ADR or the task notes.

### Available skills

Skills are project-scoped and live in `.opencode/skills/<id>/SKILL.md`. They are discovered automatically. Load the relevant skill by ID before working in its area.

| Skill | Use for |
| --- | --- |
| `rag-development` | End-to-end RAG design, stage contracts, retrieval/generation evaluation, and pipeline debugging. |
| `document-processing` | PDF/DOCX/TXT validation, extraction, cleaning, chunking, and citation metadata. |
| `embedding-generation` | Local MiniLM model loading, batching, normalization, dimension checks, and re-embedding. |
| `vector-database` | Supabase schema, pgvector indexes, similarity SQL, migrations, RLS, and query plans. |
| `gemini-integration` | Grounded prompts, context formatting, citation validation, retries, and insufficient-evidence behavior. |
| `fastapi-development` | FastAPI routes, Pydantic schemas, auth, uploads, errors, settings, and backend tests. |
| `react-development` | React/TypeScript/Tailwind upload, chat, citations, API client, states, and accessibility. |
| `testing-and-security` | Test strategy, RAG-specific tests, upload/auth/SQL/API security, secrets, and regression checks. |

## 14. Scope and dependency discipline

Avoid these unless the user explicitly approves them after a measured need:

- Microservices, API gateways, service meshes, Kubernetes.
- Kafka, RabbitMQ, Celery, Redis, or a separate job service for the initial single-instance deployment.
- LangChain, LlamaIndex, Haystack, or agent frameworks inside the application.
- A dedicated vector database (Pinecone, Weaviate, Qdrant, Chroma) when pgvector is sufficient.
- Local LLMs, Ollama, fine-tuning, or GPU infrastructure.
- GraphQL, tRPC, or a second API style alongside FastAPI REST.
- A monorepo tool, custom design system, or state-management library before the simpler option is insufficient.
- Premature caching, rate-limit infrastructure, or observability stacks that the application does not yet need.

Before adding a dependency, answer:

1. What concrete problem does it solve?
2. What is the smallest alternative using the current stack?
3. What is the maintenance, security, and bundle-size cost?
4. Is it compatible with the current Python/Node versions?
5. Can it be isolated behind an adapter so it can be replaced?

If the answer is weak, do not add it.

## 15. Verification and reporting

Every agent report must distinguish:

- **Verified** — backed by a command result, test output, query plan, or manual check with evidence.
- **Partially verified** — some checks passed, others were not run.
- **Not verified** — no evidence; state what is missing.

Never claim that an endpoint, migration, UI flow, or RAG answer "works" without evidence. When something cannot be tested because credentials or services are unavailable, say so explicitly and describe the fake or contract used instead.

Reports should include:

- What changed and why.
- Files/contracts affected.
- Commands run and their results.
- Known limitations, assumptions, and residual risks.
- The next concrete step.

## 16. Definition of done

A task is done only when:

- The behavior matches the agreed scope and acceptance criteria.
- Contracts (API, database, RAG stage interfaces) are updated and consistent.
- Tests cover the change, including negative/security cases where relevant.
- The relevant verification commands pass, or failures are documented with a plan.
- No secrets, debug artifacts, or unrelated changes are included.
- The project manager has reviewed the result and can explain the decision.

## Task 10 - Gemini grounded answer generation (2026-12-02)

Explicit user authorization for Task 10 supersedes the earlier "reserved for Task 10" phase note for this scope. The backend now includes a generation stage using the approved `google-genai` SDK: `app/rag/generation/` (prompt, adapter, citations, service), `app/api/routes/answers.py`, and `app/schemas/answers.py`. `POST /api/v1/answers` reuses Task 9 retrieval, returns grounded answers with validated `[S<n>]` citations, and returns a fixed insufficient-evidence response when retrieval is weak. The full architecture `/chat` contract with conversation persistence is still not implemented.

New server-only settings: `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-3.8-flash`), `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_OUTPUT_TOKENS`, `GEMINI_TEMPERATURE`, `GEMINI_MAX_RETRIES`, `GEMINI_MAX_CONTEXT_TOKENS`. No key was created, read, logged, or exposed. With no key configured, `/health` and `/retrieval` work and generation returns a safe 503. Live Gemini behavior and model availability are NOT VERIFIED; all provider interactions in tests are mocked.
