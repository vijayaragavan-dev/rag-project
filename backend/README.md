# Enterprise AI Knowledge Assistant — Backend

FastAPI application for the Enterprise AI Knowledge Assistant. It provides validated settings,
structured logging, request-ID and security-header middleware, the standard error envelope, a
liveness probe, and a centralized PostgreSQL connection layer with a database-backed readiness
probe.

It still contains **no** authentication, Storage, upload, ingestion, embedding, Gemini, or RAG
code, and no repositories or ORM models. Those arrive with the milestones that own them. No
migration has been applied and the application creates no database objects.

## Prerequisites

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/) for dependency management and command execution

## Setup

```sh
uv sync
```

`uv sync` creates `.venv/` and installs the runtime plus the `dev` dependency group.

## Configuration

Settings are environment-driven and validated at startup. Copy the template and edit locally:

```sh
cp .env.example .env
```

Never commit `.env` (or any file with real credentials). Only `.env.example` belongs in the
repository, and it must stay in sync with `Settings` in `app/core/config.py`; a test enforces
that the key sets match.

Database settings:

| Variable | Default | Notes |
| --- | --- | --- |
| `DATABASE_URL` | empty | `postgresql+asyncpg://user:password@host:5432/database`. Required in staging and production; empty means an explicitly unconfigured database shell in development and test. Treat it as a secret. |
| `DATABASE_POOL_SIZE` | `5` | 1–20 per process. Keep size + overflow below the Supabase pooler limit. |
| `DATABASE_MAX_OVERFLOW` | `5` | 0–20. |
| `DATABASE_POOL_TIMEOUT_SECONDS` | `10` | Wait for a pooled connection before failing the request. |
| `DATABASE_POOL_RECYCLE_SECONDS` | `1800` | Recycle idle connections. |
| `DATABASE_STATEMENT_CACHE_SIZE` | `0` | `0` is required behind a transaction-mode pooler. |
| `DATABASE_COMMAND_TIMEOUT_SECONDS` | `10` | Per-statement timeout for request transactions. |
| `DATABASE_CONNECT_TIMEOUT_SECONDS` | `5` | asyncpg connect timeout, distinct from pool acquisition. |
| `DATABASE_READY_TIMEOUT_SECONDS` | `2` | Upper bound on the `/ready` probe. |

`DATABASE_URL` must use the `postgresql+asyncpg` scheme and include a username, password, host,
and database name. Validation errors name the variable and never echo the value. The URL is
held in a `SecretStr` and is never logged or returned.

`DATABASE_WORKER_URL` and the worker pool settings are **not** read yet: there is no worker
process in this milestone.

## Database layer

- **Driver and model:** SQLAlchemy 2.x async engine over `asyncpg`, SQLAlchemy Core only. There
  are no ORM models, no declarative base, and no SQL beyond the readiness `SELECT 1`. This is
  the stack approved in `AGENTS.md` §3.1 and matches `docs/architecture/database-design.md`
  §5.6.
- **Lifecycle:** one engine per process, built in the application lifespan and disposed on
  shutdown. Engine creation is lazy, so a database outage does not prevent `/health` from
  serving; readiness is the gate. In staging and production a missing `DATABASE_URL` fails
  startup with a message naming the variable.
- **Pool:** bounded pool with pre-ping, recycle, a pool-acquisition timeout, an asyncpg connect
  timeout, a command timeout, and `hide_parameters=True`. Statement caches are disabled by
  default because the Supabase transaction pooler requires it.
- **Dependency injection:** `app/api/deps.py` provides `get_database` (503
  `database_unavailable` when the client is absent, unconfigured, or disposed) and
  `get_connection`, which yields a connection inside a transaction that commits on success and
  rolls back on error. Driver and pool failures are mapped to the same 503 envelope and logged
  sanitized, so a database outage never becomes a 500 with driver text. No route uses them yet.
- **Write ordering:** FastAPI runs request-scoped yield dependencies after the response is sent,
  so a route that must commit before responding (any write) has to declare
  `Depends(get_connection, scope="function")` or commit explicitly. Read routes can use the
  default scope.
- **Errors:** failures are caught at the readiness and request boundaries, logged with the
  exception type and a message from which the whole database URL, credentials, tokens, and JWTs
  have been removed, and reported as `503` without host, DSN, SQL, or exception text. `/ready`
  fails closed if the probe itself raises.
- **Not implemented:** the startup `current_user` / `rolbypassrls` / RLS assertions from
  `database-design.md` §5.6 require the applied schema and belong to the migration milestone.
  A passing `/ready` proves connectivity only, not that RLS is active.

## Run

```sh
uv run uvicorn app.main:app --reload --no-server-header
```

`--no-server-header` keeps the framework/version `Server` header off responses. The API listens
on `http://127.0.0.1:8000` by default.

- `GET /health` is liveness only: `200 {"status":"ok"}`, no dependency checks.
- `GET /ready` runs `SELECT 1` inside `DATABASE_READY_TIMEOUT_SECONDS`:
  - `200 {"status":"ready","checks":{"database":"ok"}}`
  - `503` `not_ready`, `details.checks.database` = `not_configured` (no URL) or `unavailable`
    (probe failed or timed out).

  The embedding-model check documented in `docs/architecture/api-contracts.md` §7.2 is not
  implemented yet; `checks` currently contains only `database`.

## Verify

```sh
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run python -c "import app.main"
```

The default suite is deterministic: no network, no model downloads, and no real `.env` file
(test settings use `Settings(_env_file=None, ...)`). The live database checks are skipped unless
`TEST_DATABASE_URL` points at a disposable PostgreSQL instance:

```sh
TEST_DATABASE_URL=postgresql+asyncpg://user:password@127.0.0.1:55432/db \
  uv run pytest -q tests/integration -rs
```

Those tests issue `SELECT 1` only. Do not point them at Supabase.

## Task 10 - Grounded answer generation

`POST /api/v1/answers` is authenticated and reuses the Task 9 retrieval service. Request: `{"question": "...", "documentIds": [...]}` (optional filter, max 20). Response fields: `answer`, `citations`, `insufficientEvidence`, `answerGenerated`, `model`, `requestId`, `usage`, `contextTokens`, `attempts`, `latencyMs`. Citations are validated against the current user's retrieved chunks before return.

Gemini settings are server-only: `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_OUTPUT_TOKENS`, `GEMINI_TEMPERATURE`, `GEMINI_MAX_RETRIES`, `GEMINI_MAX_CONTEXT_TOKENS`. With no key, generation returns `503 generation_unavailable` while `/health` and `/retrieval` remain available. This endpoint does not persist conversations; the architecture's `/chat` persistence contract remains unimplemented.

Verification: 390 passed, 1 skipped with disposable local DB; offline suite and final gates recorded in `report.txt`. No real Gemini API call was made.
