"""Vector search through the approved, owner-guarded SQL function."""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError

logger = logging.getLogger("app.retrieval")


class RetrievalRepository:
    async def search(
        self,
        connection: AsyncConnection,
        *,
        user_id: UUID,
        embedding: list[float],
        document_ids: list[UUID] | None,
        top_k: int,
        min_similarity: float,
        ef_search: int,
    ) -> list[dict[str, object]]:
        # hnsw.ef_search is transaction-local: a pool-level SET would not apply
        # reliably to the connection executing this query.
        ef_statement = text("select set_config('hnsw.ef_search', :ef_search, true)")
        search_statement = text(
            """
            select chunk_id, document_id, document_name, chunk_index, content,
                   token_count, page_start, page_end, section, similarity, content_hash
            from public.match_document_chunks(
              cast(:embedding as vector), :user_id, :document_ids, :top_k, :min_similarity)
            """
        )
        literal = "[" + ",".join(format(value, ".9g") for value in embedding) + "]"
        try:
            await connection.execute(ef_statement, {"ef_search": str(ef_search)})
            result = await connection.execute(
                search_statement,
                {
                    "embedding": literal,
                    "user_id": user_id,
                    "document_ids": document_ids or None,
                    "top_k": top_k,
                    "min_similarity": min_similarity,
                },
            )
            rows = [dict(row) for row in result.mappings()]
        except SQLAlchemyError as exc:
            logger.warning(
                "vector_search_failed",
                extra={"event": "vector_search_failed", "error_type": type(exc).__name__},
            )
            raise AppError(
                "retrieval_failed",
                "Document retrieval is temporarily unavailable.",
                status_code=503,
            ) from None
        return rows
