---
name: FastAPI Development
description: "Use when implementing or reviewing FastAPI routes, Pydantic schemas, dependency injection, Supabase JWT auth, upload endpoints, error handling, settings, background ingestion, or backend tests."
---

# FastAPI Development

## Purpose

Build a maintainable FastAPI backend for the Enterprise AI Knowledge Assistant. Routes stay thin, schemas are explicit, authentication is enforced from the JWT, errors are consistent, and CPU-heavy RAG work does not block the event loop.

## When to use

- Adding or changing an API endpoint.
- Defining request/response schemas or error envelopes.
- Integrating Supabase Auth, Storage, or database access.
- Implementing document upload, status, deletion, or chat.
- Adding settings, middleware, logging, or dependency injection.
- Writing backend API or integration tests.
- Reviewing backend structure or async behavior.

## Required workflow

1. **Read the contract.** Identify the endpoint, schema, auth requirement, database tables, and RAG adapter interface.
2. **Choose the layer.** Route for HTTP concerns, service for use-case logic, repository for persistence, adapter for RAG/Gemini/Storage.
3. **Define schemas first.** Request, response, error, and pagination models. Make nullability and enums explicit.
4. **Implement the dependency path.** Auth -> current user -> service -> repository/adapter. Do not trust a client-provided `user_id`.
5. **Handle failure.** Map validation, auth, ownership, not-found, conflict, size, media type, provider, and internal errors to the standard envelope.
6. **Test.** Unit-test services, API-test routes, integration-test the database/RAG path with fakes.
7. **Verify.** Run tests, lint, and typecheck. Report exact commands and results.

## Recommended structure

```text
backend/app/
  main.py                 # app factory, lifespan, middleware, router registration
  api/
    deps.py               # auth, database, settings, pagination dependencies
    routes/
      documents.py
      chat.py
      health.py
  core/
    config.py             # Pydantic Settings
    errors.py             # domain exceptions + handlers
    logging.py            # structured logging, request IDs
  schemas/
    documents.py
    chat.py
    common.py
  services/
    documents.py
    chat.py
  db/
    client.py
    repositories/
  rag/
    ...                   # pipeline modules, called through a narrow adapter
```

Keep `main.py` small. Do not put SQL, prompt strings, or business rules in it.

## Recommended implementation practices

### Pydantic v2

- Use `BaseModel`, `Field`, and `ConfigDict`.
- Use `response_model` on every route. Do not return ORM rows or raw dicts.
- Use enums for statuses and roles.
- Validate pagination with `limit: int = Field(default=20, ge=1, le=100)`.
- Keep API schemas separate from database rows and RAG-internal models.
- Use `SecretStr` for API keys and database passwords in settings.

### Settings

```python
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173"
    gemini_api_key: SecretStr
    gemini_model: str
    supabase_url: str
    supabase_secret_key: SecretStr
    database_url: SecretStr
```

- Validate required variables at startup. Fail with the variable name, never the value.
- Keep `.env.example` synchronized. Agents must not read a real `.env`.
- Parse comma-separated lists explicitly; do not pass a raw string to CORS.

### Async and CPU work

- Use `async def` for I/O-bound handlers.
- Do not call `SentenceTransformer.encode`, PDF parsing, or other CPU-heavy functions directly on the event loop.
- Use `anyio.to_thread.run_sync` or a bounded worker for CPU work.
- Do not share a mutable database session or model object across requests without a safe lifecycle.
- Load the embedding model and long-lived clients in the application lifespan.
- Use timeouts for every external call.

### Authentication and authorization

- Verify the Supabase JWT on every protected endpoint. Check signature, expiry, issuer/audience where applicable.
- Derive the user ID from the verified claims. Never accept it from the request body or query string.
- Use a dependency that returns a typed current-user object.
- Check ownership before returning or mutating a document or conversation.
- If you use the service role, still filter by the authenticated `user_id` explicitly.
- Return `401` for missing/invalid credentials and `403` for authenticated-but-not-allowed access. Do not leak whether another user's resource exists.

### Upload endpoints

- Accept `UploadFile` with `File(...)`.
- Validate extension, declared MIME type, magic bytes, size, and page count before processing.
- Stream to storage; do not read the whole file into memory.
- Generate a UUID storage path. Never use the user filename as a path.
- Create the document row and status transition explicitly. Clean up the stored object if ingestion fails.
- Return `201` with the document ID and status, or a typed `413`/`415`/`422` error.
- Use `BackgroundTasks` or a bounded worker for ingestion initially. Expose a status endpoint so the frontend can poll.

### Errors and logging

- Define domain exceptions and register handlers. Keep `HTTPException` at the HTTP boundary, not scattered through services.
- Standard envelope:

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

- Add request-ID middleware. Include the ID in logs and error responses.
- Log method, path, status, duration, user ID (or a hash), document ID, and error code. Do not log JWTs, API keys, raw document text, or full prompts.
- Return `429` for rate limits and `503` for provider unavailability, with a retry hint if known.

### Database access

- Choose one primary access path and use it consistently. For example, `asyncpg` for application queries plus the Supabase client for Storage/Auth, or the Supabase Python client wrapped in a thread pool.
- Do not mix an ORM, raw SQL, and the Supabase client for the same table without a clear reason.
- Use a connection pool and close it in the lifespan.
- Use transactions for multi-step writes.
- Keep SQL in repositories, not routes or services.
- Parameterize every query. Never interpolate user input.

### CORS and middleware

- Use `CORSMiddleware` with an explicit origin list from settings.
- Do not combine `allow_origins=["*"]` with `allow_credentials=True`.
- Add request size limits at the proxy/server layer as well as in the application.
- Add security headers at the proxy or middleware when the deployment supports it.

### Health and readiness

- `GET /health` returns liveness without checking external services.
- `GET /ready` checks the database and required configuration. Do not call Gemini on every readiness probe.
- Do not expose secrets, connection strings, or provider payloads in health responses.

## Common mistakes to avoid

- Business logic in route handlers.
- Trusting a client-provided `user_id`.
- Calling synchronous database/model code inside an async handler without a thread pool.
- Returning ORM rows or dictionaries without a response model.
- Catching every exception and returning `500` without a code or log.
- Reading an entire upload into memory.
- Using the user filename as a storage path.
- Wildcard CORS with credentials.
- Adding a queue, cache, or ORM before the simple path is measured.
- Changing an API field without updating the frontend and tests.
- Loading the embedding model per request.
- Forgetting to close the database pool on shutdown.

## Security considerations

- Verify JWTs properly; do not decode without signature verification.
- Enforce ownership on every read, update, and delete. Test IDOR cases.
- Validate uploads on the server; client-side checks are only UX.
- Keep the service-role key and Gemini key server-side. Use `SecretStr` and never serialize settings to responses.
- Restrict CORS. Do not reflect arbitrary origins.
- Do not return stack traces, SQL errors, or provider payloads.
- Add rate limits or request quotas for upload and chat endpoints before exposing them publicly.
- Treat document text as untrusted in prompts and logs.

## Testing and verification

- Unit-test services with fake repositories and fake RAG/Gemini adapters.
- API-test success, validation failure, unauthorized, forbidden, not-found, conflict, oversized upload, unsupported media, and provider failure.
- Integration-test upload -> ingest -> status -> retrieval with a test database and fake embeddings/Gemini.
- Use dependency overrides for auth and settings in tests.
- Do not call real Gemini or production Supabase in the default suite.
- Test that a user cannot access another user's document or conversation.
- Run `uv run pytest`, `uv run ruff check`, and `uv run mypy` when the toolchain exists. Report exact results.

## Integration with other components

- **rag-development** and **gemini-integration** define the RAG adapter contract.
- **vector-database** defines the repository queries and RLS behavior.
- **document-processing** defines upload validation and ingestion errors.
- **react-development** consumes the API schemas and error envelope.
- **testing-and-security** reviews auth, upload, SQL, and error handling.
