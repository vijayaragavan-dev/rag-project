# Enterprise AI Knowledge Assistant

A production-oriented Retrieval-Augmented Generation (RAG) application for private document knowledge. Users upload PDF, DOCX, and TXT documents, ask natural-language questions, and receive grounded answers with citations to the source material.

## Stack

- Frontend: React, TypeScript, Vite, Tailwind CSS, React Router
- Backend: Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy Core, asyncpg
- Auth: Supabase Auth (JWT)
- Database: PostgreSQL with pgvector
- Storage: Supabase Storage (private bucket, backend-authorized signed URLs)
- Embeddings: local `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions)
- Generation: Google Gemini through the official `google-genai` SDK

## Repository layout

```text
backend/     FastAPI application, RAG pipeline, tests
frontend/    React application, Vitest tests
supabase/    Eight ordered schema migrations and RLS regression test
docs/        Architecture, ADRs, integration evidence, hardening reports
.opencode/   Project agents and skills
```

## Local setup

No `.env` file is required to inspect this repository. Only the `.env.example` files are tracked.

### Backend

```sh
cd backend
uv sync
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Required environment variables are documented in `backend/.env.example`. Database URLs, the Supabase secret key, and the Gemini API key are server-only.

### Frontend

```sh
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Public frontend variables are documented in `frontend/.env.example`: `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_PUBLISHABLE_KEY`. Never place secret keys in `VITE_*` variables.

### Database

Apply the migrations in `supabase/migrations/` to a disposable PostgreSQL database with pgvector. Do not apply them to a live project without separate approval. A zero-policy private Storage bucket is intentional (ADR 0003).

## Verification

Backend:

```sh
cd backend
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy app
```

Frontend:

```sh
cd frontend
npm run test
npm run lint
npm run format:check
npm run typecheck
npm run build
npm audit
```

## Documentation

- `report.txt` — Tasks 3–15 execution history
- `docs/progress.md` — milestone checkpoint record
- `docs/frontend-integration/` — API audit and frontend design
- `docs/integration/` — local E2E integration plan and results
- `docs/hardening/` — Task 12C–14 reports
- `docs/architecture/` — approved architecture baseline
- `docs/adr/` — architecture decision records

## Security

Secrets are never committed. The service-role-equivalent Supabase secret key, Gemini key, database URLs, and JWT secrets stay server-side. Supabase JS in the browser is used for authentication only; the browser never connects directly to PostgreSQL or Storage.

## Status

All Tasks 1–14 are implemented and locally verified. Live Supabase and real Gemini behavior remain unverified and require explicit authorization.
