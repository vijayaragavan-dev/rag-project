"""Chunk persistence with pgvector, SQLAlchemy Core only."""

from __future__ import annotations

import hashlib
import logging
import unicodedata
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError
from app.rag.ingestion.models import Chunk

logger = logging.getLogger("app.embeddings")


def content_hash(content: str) -> str:
    return hashlib.sha256(unicodedata.normalize("NFKC", content).encode("utf-8")).hexdigest()


def vector_literal(values: list[float]) -> str:
    """Render a pgvector literal from validated floats; no user text is involved."""
    return "[" + ",".join(format(value, ".9g") for value in values) + "]"


class ChunkRepository:
    def __init__(self, dimension: int = 384) -> None:
        self._dimension = dimension

    async def delete_for_document(
        self, connection: AsyncConnection, *, document_id: UUID, user_id: UUID
    ) -> int:
        statement = text(
            "delete from public.document_chunks where document_id = :id and user_id = :user_id"
        )
        try:
            result = await connection.execute(statement, {"id": document_id, "user_id": user_id})
        except SQLAlchemyError as exc:
            logger.warning(
                "chunk_delete_failed",
                extra={"event": "chunk_delete_failed", "error_type": type(exc).__name__},
            )
            raise AppError(
                "database_unavailable",
                "The service is temporarily unavailable.",
                status_code=503,
            ) from None
        return result.rowcount or 0

    async def insert_many(
        self,
        connection: AsyncConnection,
        *,
        document_id: UUID,
        user_id: UUID,
        chunks: list[Chunk],
        embeddings: list[list[float]],
        model: str,
        revision: str,
        chunk_id_factory: Any = None,
    ) -> int:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have equal length")
        make_id = chunk_id_factory or (lambda _index: uuid4())
        statement = text(
            """
            insert into public.document_chunks(
              id, document_id, user_id, chunk_index, content, token_count,
              page_start, page_end, section, content_hash,
              embedding_model, embedding_revision, embedding, metadata)
            values (
              :id, :document_id, :user_id, :chunk_index, :content, :token_count,
              :page_start, :page_end, :section, :content_hash,
              :model, :revision, cast(:embedding as vector), '{}'::jsonb)
            on conflict (document_id, chunk_index) do nothing
            """
        )
        parameters = []
        for chunk, vector in zip(chunks, embeddings, strict=False):
            if len(vector) != self._dimension:
                raise ValueError("embedding dimension does not match the configured dimension")
            parameters.append(
                {
                    "id": make_id(chunk.chunk_index),
                    "document_id": document_id,
                    "user_id": user_id,
                    "chunk_index": chunk.chunk_index,
                    "content": chunk.content,
                    "token_count": min(max(chunk.token_count, 1), 256),
                    "page_start": chunk.page_start,
                    "page_end": chunk.page_end,
                    "section": chunk.section,
                    "content_hash": content_hash(chunk.content),
                    "model": model,
                    "revision": revision,
                    "embedding": vector_literal(vector),
                }
            )
        count_statement = text(
            """
            select count(*) from public.document_chunks
            where document_id = :document_id and user_id = :user_id
            """
        )
        try:
            before = await connection.execute(
                count_statement, {"document_id": document_id, "user_id": user_id}
            )
            await connection.execute(statement, parameters)
            after = await connection.execute(
                count_statement, {"document_id": document_id, "user_id": user_id}
            )
        except SQLAlchemyError as exc:
            logger.warning(
                "chunk_insert_failed",
                extra={"event": "chunk_insert_failed", "error_type": type(exc).__name__},
            )
            raise AppError(
                "database_unavailable",
                "The service is temporarily unavailable.",
                status_code=503,
            ) from None
        return int(after.scalar_one()) - int(before.scalar_one())
