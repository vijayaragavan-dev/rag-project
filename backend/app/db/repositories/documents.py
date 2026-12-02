"""User-scoped document persistence built on SQLAlchemy Core.

Every method requires an ``AsyncConnection`` whose transaction has already had
the verified identity installed with ``set_request_claims``. Ownership is
additionally expressed in every SQL predicate; RLS is defense in depth.
"""

from __future__ import annotations

import builtins
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from app.auth.context import AuthContext
from app.core.errors import AppError
from app.db.claims import set_request_claims
from app.db.client import sanitize_database_error

logger = logging.getLogger("app.documents")

DATABASE_UNAVAILABLE_CODE = "database_unavailable"
DATABASE_UNAVAILABLE_MESSAGE = "The service is temporarily unavailable."

DOCUMENT_COLUMNS = """
  id, user_id, filename, mime_type, size_bytes, page_count, status,
  error_code, error_message, ingestion_attempts, chunk_count,
  storage_path, content_hash, created_at, updated_at
"""


@dataclass(frozen=True, slots=True)
class DocumentRecord:
    id: UUID
    user_id: UUID
    filename: str
    mime_type: str
    size_bytes: int
    page_count: int | None
    status: str
    error_code: str | None
    error_message: str | None
    ingestion_attempts: int
    chunk_count: int
    storage_path: str
    content_hash: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, row: Any) -> DocumentRecord:
        return cls(
            id=row.id,
            user_id=row.user_id,
            filename=row.filename,
            mime_type=row.mime_type,
            size_bytes=row.size_bytes,
            page_count=row.page_count,
            status=row.status,
            error_code=row.error_code,
            error_message=row.error_message,
            ingestion_attempts=row.ingestion_attempts,
            chunk_count=row.chunk_count,
            storage_path=row.storage_path,
            content_hash=row.content_hash,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


def _unavailable() -> AppError:
    return AppError(
        DATABASE_UNAVAILABLE_CODE,
        DATABASE_UNAVAILABLE_MESSAGE,
        status_code=503,
    )


class DocumentRepository:
    """All document queries; never returns a row owned by another user."""

    async def bind_identity(
        self,
        connection: AsyncConnection,
        auth: AuthContext,
        *,
        issuer: str | None = None,
    ) -> None:
        await set_request_claims(connection, auth, issuer=issuer)

    async def insert(
        self,
        connection: AsyncConnection,
        *,
        document_id: UUID,
        user_id: UUID,
        filename: str,
        mime_type: str,
        size_bytes: int,
        storage_path: str,
        content_hash: str,
    ) -> DocumentRecord:
        statement = text(
            f"""
            insert into public.documents
              ({DOCUMENT_COLUMNS})
            values
              (:id, :user_id, :filename, :mime_type, :size_bytes, null,
               'pending', null, null, 0, 0, :storage_path, :content_hash, now(), now())
            returning {DOCUMENT_COLUMNS}
            """
        )
        try:
            result = await connection.execute(
                statement,
                {
                    "id": document_id,
                    "user_id": user_id,
                    "filename": filename,
                    "mime_type": mime_type,
                    "size_bytes": size_bytes,
                    "storage_path": storage_path,
                    "content_hash": content_hash,
                },
            )
            row = result.mappings().one()
        except SQLAlchemyError as exc:
            logger.warning(
                "document_insert_failed",
                extra={"event": "document_insert_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return DocumentRecord.from_row(row)

    async def find_active_by_hash(
        self, connection: AsyncConnection, *, user_id: UUID, content_hash: str
    ) -> DocumentRecord | None:
        statement = text(
            f"""
            select {DOCUMENT_COLUMNS} from public.documents
            where user_id = :user_id and content_hash = :content_hash
              and status <> 'deleting'
            order by created_at desc, id desc
            limit 1
            """
        )
        try:
            result = await connection.execute(
                statement, {"user_id": user_id, "content_hash": content_hash}
            )
            row = result.mappings().first()
        except SQLAlchemyError as exc:
            logger.warning(
                "document_lookup_failed",
                extra={"event": "document_lookup_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return DocumentRecord.from_row(row) if row is not None else None

    async def get(
        self,
        connection: AsyncConnection,
        *,
        document_id: UUID,
        user_id: UUID,
        include_deleting: bool = False,
    ) -> DocumentRecord | None:
        deleting_predicate = "" if include_deleting else "and status <> 'deleting'"
        statement = text(
            f"""
            select {DOCUMENT_COLUMNS} from public.documents
            where id = :id and user_id = :user_id {deleting_predicate}
            limit 1
            """
        )
        try:
            result = await connection.execute(statement, {"id": document_id, "user_id": user_id})
            row = result.mappings().first()
        except SQLAlchemyError as exc:
            logger.warning(
                "document_get_failed",
                extra={"event": "document_get_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return DocumentRecord.from_row(row) if row is not None else None

    async def list(
        self,
        connection: AsyncConnection,
        *,
        user_id: UUID,
        status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[DocumentRecord], int]:
        status_predicate = "" if status is None else "and status = :status"
        parameters: dict[str, object] = {
            "user_id": user_id,
            "status": status,
            "limit": limit,
            "offset": offset,
        }
        try:
            rows = await connection.execute(
                text(
                    f"""
                    select {DOCUMENT_COLUMNS} from public.documents
                    where user_id = :user_id and status <> 'deleting' {status_predicate}
                    order by created_at desc, id desc
                    limit :limit offset :offset
                    """
                ),
                parameters,
            )
            total_row = await connection.execute(
                text(
                    f"""
                    select count(*) as total from public.documents
                    where user_id = :user_id and status <> 'deleting' {status_predicate}
                    """
                ),
                parameters,
            )
        except SQLAlchemyError as exc:
            logger.warning(
                "document_list_failed",
                extra={"event": "document_list_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        items = [DocumentRecord.from_row(row) for row in rows.mappings()]
        return items, int(total_row.scalar_one())

    async def mark_deleting(
        self, connection: AsyncConnection, *, document_id: UUID, user_id: UUID
    ) -> bool:
        statement = text(
            """
            update public.documents
            set status = 'deleting', error_code = null, error_message = null,
                updated_at = now()
            where id = :id and user_id = :user_id and status <> 'deleting'
            """
        )
        try:
            result = await connection.execute(statement, {"id": document_id, "user_id": user_id})
        except SQLAlchemyError as exc:
            logger.warning(
                "document_deleting_failed",
                extra={"event": "document_deleting_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return result.rowcount == 1

    async def redact_citations(
        self, connection: AsyncConnection, *, document_id: UUID, user_id: UUID
    ) -> int:
        """Replace the snippet of every citation that targets this document.

        The immutability trigger permits exactly this value and only while the
        source document is `deleting`.
        """
        statement = text(
            """
            update public.messages m
            set citations = (
              select coalesce(
                jsonb_agg(
                  case when element ->> 'document_id' = :document_id
                    then jsonb_set(element, '{snippet}', to_jsonb('[source deleted]'::text))
                    else element
                  end order by ordinal
                ),
                '[]'::jsonb
              )
              from jsonb_array_elements(m.citations) with ordinality as items(element, ordinal)
            )
            where m.user_id = :user_id
              and exists (
                select 1 from jsonb_array_elements(m.citations) as cited(element)
                where element ->> 'document_id' = :document_id
              )
            """
        )
        try:
            result = await connection.execute(
                statement, {"document_id": str(document_id), "user_id": user_id}
            )
        except SQLAlchemyError as exc:
            logger.warning(
                "citation_redaction_failed",
                extra={"event": "citation_redaction_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return result.rowcount or 0

    async def delete(
        self, connection: AsyncConnection, *, document_id: UUID, user_id: UUID
    ) -> bool:
        statement = text(
            """
            delete from public.documents
            where id = :id and user_id = :user_id and status = 'deleting'
            """
        )
        try:
            result = await connection.execute(statement, {"id": document_id, "user_id": user_id})
        except SQLAlchemyError as exc:
            logger.warning(
                "document_delete_failed",
                extra={"event": "document_delete_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return result.rowcount == 1

    async def retry(
        self, connection: AsyncConnection, *, document_id: UUID, user_id: UUID
    ) -> DocumentRecord | None:
        statement = text(
            f"""
            update public.documents
            set status = 'pending', error_code = null, error_message = null,
                processing_started_at = null, ingested_at = null, chunk_count = 0,
                updated_at = now()
            where id = :id and user_id = :user_id and status = 'failed'
              and ingestion_attempts < :max_attempts
            returning {DOCUMENT_COLUMNS}
            """
        )
        try:
            result = await connection.execute(
                statement,
                {"id": document_id, "user_id": user_id, "max_attempts": 3},
            )
            row = result.mappings().one_or_none()
        except SQLAlchemyError as exc:
            logger.warning(
                "document_retry_failed",
                extra={"event": "document_retry_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return DocumentRecord.from_row(row) if row is not None else None

    async def list_pending_for_recovery(
        self, connection: AsyncConnection, *, limit: int
    ) -> builtins.list[DocumentRecord]:
        statement = text(
            f"""
            select {DOCUMENT_COLUMNS} from public.documents
            where status = 'pending'
            order by created_at asc, id asc
            limit :limit
            """
        )
        try:
            result = await connection.execute(statement, {"limit": limit})
            return [DocumentRecord.from_row(row) for row in result.mappings()]
        except SQLAlchemyError as exc:
            logger.warning(
                "recovery_scan_failed",
                extra={"event": "recovery_scan_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None

    async def fail_document(
        self,
        connection: AsyncConnection,
        *,
        document_id: UUID,
        user_id: UUID,
        error_code: str,
        error_message: str,
    ) -> DocumentRecord | None:
        statement = text(
            f"""
            update public.documents
            set status = 'failed', error_code = :error_code,
                error_message = left(:error_message, 500), updated_at = now()
            where id = :id and user_id = :user_id and status = 'processing'
            returning {DOCUMENT_COLUMNS}
            """
        )
        try:
            result = await connection.execute(
                statement,
                {
                    "id": document_id,
                    "user_id": user_id,
                    "error_code": error_code,
                    "error_message": error_message,
                },
            )
            row = result.mappings().one_or_none()
        except SQLAlchemyError as exc:
            logger.warning(
                "document_fail_failed",
                extra={"event": "document_fail_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return DocumentRecord.from_row(row) if row is not None else None

    async def complete_document(
        self,
        connection: AsyncConnection,
        *,
        document_id: UUID,
        user_id: UUID,
        chunk_count: int,
        page_count: int | None,
    ) -> DocumentRecord | None:
        statement = text(
            f"""
            update public.documents
            set status = 'ready', ingested_at = now(), chunk_count = :chunk_count,
                page_count = :page_count, updated_at = now()
            where id = :id and user_id = :user_id and status = 'processing'
            returning {DOCUMENT_COLUMNS}
            """
        )
        try:
            result = await connection.execute(
                statement,
                {
                    "id": document_id,
                    "user_id": user_id,
                    "chunk_count": chunk_count,
                    "page_count": page_count,
                },
            )
            row = result.mappings().one_or_none()
        except SQLAlchemyError as exc:
            logger.warning(
                "document_complete_failed",
                extra={
                    "event": "document_complete_failed",
                    "error_type": type(exc).__name__,
                    "error": sanitize_database_error(exc),
                },
            )
            raise _unavailable() from None
        return DocumentRecord.from_row(row) if row is not None else None

    async def increment_attempt(
        self, connection: AsyncConnection, *, document_id: UUID, user_id: UUID
    ) -> DocumentRecord | None:
        statement = text(
            f"""
            update public.documents
            set ingestion_attempts = ingestion_attempts + 1,
                status = 'processing', processing_started_at = now(), updated_at = now()
            where id = :id and user_id = :user_id and status = 'pending'
            returning {DOCUMENT_COLUMNS}
            """
        )
        try:
            result = await connection.execute(statement, {"id": document_id, "user_id": user_id})
            row = result.mappings().one_or_none()
        except SQLAlchemyError as exc:
            logger.warning(
                "document_claim_failed",
                extra={"event": "document_claim_failed", "error_type": type(exc).__name__},
            )
            raise _unavailable() from None
        return DocumentRecord.from_row(row) if row is not None else None
