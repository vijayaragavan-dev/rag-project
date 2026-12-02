"""Task 12C local performance probe. Prints aggregate durations only, no secrets."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from datetime import UTC, datetime

from app.auth.context import AuthContext
from app.core.config import Settings
from app.db.claims import set_request_claims
from app.db.client import create_database
from app.db.repositories.retrieval import RetrievalRepository
from app.rag.embeddings.service import EmbeddingService

USER_A = uuid.UUID("d20c023b-77f8-5854-b65f-95296a8f9c38")


async def main() -> None:
    dsn = os.environ["TEST_DATABASE_URL"]
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=dsn,
        supabase_url="https://project.supabase.co",
        supabase_jwt_issuer="https://project.supabase.co/auth/v1",
    )
    embeddings = EmbeddingService(settings)
    started = time.perf_counter()
    vectors = await embeddings.encode(["first text", "second text"] + ["policy text"] * 6)
    model_ms = (time.perf_counter() - started) * 1000

    started = time.perf_counter()
    await embeddings.encode(["repeat text", "repeat text"])
    warm_ms = (time.perf_counter() - started) * 1000

    database = create_database(settings)
    auth = AuthContext(user_id=USER_A, role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC))
    repo = RetrievalRepository()
    timings: list[float] = []
    async with database.transaction() as connection:
        await set_request_claims(connection, auth, issuer=settings.jwt_issuer)
        for _ in range(5):
            started = time.perf_counter()
            await repo.search(
                connection,
                user_id=USER_A,
                embedding=vectors[0],
                document_ids=None,
                top_k=8,
                min_similarity=0.3,
                ef_search=100,
            )
            timings.append((time.perf_counter() - started) * 1000)
    await database.dispose()

    result = {
        "environment": "local Windows container pgvector 0.8.7, CPU MiniLM",
        "cold_encode_8_texts_ms": round(model_ms, 1),
        "warm_encode_2_texts_ms": round(warm_ms, 1),
        "vector_search_5_runs_ms": [round(value, 1) for value in timings],
        "vector_search_median_ms": round(sorted(timings)[len(timings) // 2], 1),
        "model": settings.embedding_model,
        "revision": settings.embedding_model_revision,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
