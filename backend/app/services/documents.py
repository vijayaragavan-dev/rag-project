"""Document use cases. Routes stay thin; persistence uses SQLAlchemy Core."""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from app.auth.context import AuthContext
from app.core.config import Settings
from app.core.errors import AppError
from app.db.client import Database
from app.db.repositories.documents import DocumentRecord, DocumentRepository
from app.schemas.documents import UploadValidation
from app.storage.port import StoragePort, StorageUnavailableError, object_path

logger = logging.getLogger("app.documents")

NOT_FOUND_CODE = "document_not_found"
NOT_FOUND_MESSAGE = "The requested document does not exist."
DUPLICATE_CODE = "duplicate_document"
DUPLICATE_MESSAGE = "This document has already been uploaded."
NOT_RETRYABLE_CODE = "document_not_retryable"
NOT_RETRYABLE_MESSAGE = "Only failed documents can be retried."
RETRY_LIMIT_CODE = "retry_limit_reached"
RETRY_LIMIT_MESSAGE = "This document has reached the retry limit."
NOT_READY_CODE = "document_not_ready"
NOT_READY_MESSAGE = "The document is not ready for this operation."
STORAGE_UNAVAILABLE_CODE = "storage_unavailable"
STORAGE_UNAVAILABLE_MESSAGE = "File storage is temporarily unavailable."
STORAGE_CLEANUP_CODE = "storage_cleanup_pending"
STORAGE_CLEANUP_MESSAGE = "File cleanup is still pending."


def _not_found() -> AppError:
    return AppError(NOT_FOUND_CODE, NOT_FOUND_MESSAGE, status_code=404)


def _storage_unavailable() -> AppError:
    return AppError(STORAGE_UNAVAILABLE_CODE, STORAGE_UNAVAILABLE_MESSAGE, status_code=503)


@dataclass(slots=True)
class UploadResult:
    record: DocumentRecord
    location: str


class DocumentService:
    """Coordinates validation, storage, and the document repository."""

    @property
    def settings(self) -> Settings:
        return self._settings

    def __init__(
        self,
        *,
        database: Database,
        repository: DocumentRepository,
        storage: StoragePort,
        settings: Settings,
    ) -> None:
        self._database = database
        self._repository = repository
        self._storage = storage
        self._settings = settings

    async def create(
        self,
        auth: AuthContext,
        *,
        filename: str,
        mime_type: str,
        content: bytes,
    ) -> UploadResult:
        if not filename.strip():
            raise AppError("validation_error", "The request is invalid.", status_code=422)
        try:
            safe_name = UploadValidation.sanitize_filename(filename)
            canonical_mime = UploadValidation.canonical_mime(safe_name)
        except ValueError as exc:
            raise AppError(
                "unsupported_media_type",
                "Only PDF, DOCX, and TXT files are supported.",
                status_code=415,
            ) from exc
        if mime_type != canonical_mime:
            raise AppError(
                "unsupported_media_type",
                "Only PDF, DOCX, and TXT files are supported.",
                status_code=415,
            )
        if not content:
            raise AppError("empty_document", "The file is empty.", status_code=422)
        max_bytes = self._settings.max_upload_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise AppError(
                "upload_too_large", "The file exceeds the upload limit.", status_code=413
            )

        content_hash = hashlib.sha256(content).hexdigest()
        document_id = uuid.uuid4()
        object_id = uuid.uuid4()
        extension = safe_name.rsplit(".", 1)[-1].lower()
        path = object_path(auth.user_id, document_id, object_id, extension)

        async with self._database.transaction() as connection:
            await self._repository.bind_identity(connection, auth, issuer=self._settings.jwt_issuer)
            duplicate = await self._repository.find_active_by_hash(
                connection, user_id=auth.user_id, content_hash=content_hash
            )
        if duplicate is not None:
            raise AppError(
                DUPLICATE_CODE,
                DUPLICATE_MESSAGE,
                status_code=409,
                details={"documentId": str(duplicate.id), "status": duplicate.status},
            )

        try:
            await self._storage.upload(
                bucket="documents",
                path=path,
                content=content,
                content_type=canonical_mime,
            )
        except StorageUnavailableError as exc:
            raise _storage_unavailable() from exc

        try:
            async with self._database.transaction() as connection:
                await self._repository.bind_identity(
                    connection, auth, issuer=self._settings.jwt_issuer
                )
                record = await self._repository.insert(
                    connection,
                    document_id=document_id,
                    user_id=auth.user_id,
                    filename=safe_name,
                    mime_type=canonical_mime,
                    size_bytes=len(content),
                    storage_path=path,
                    content_hash=content_hash,
                )
        except AppError:
            await self._storage.delete(bucket="documents", path=path)
            raise
        return UploadResult(record=record, location=f"/api/v1/documents/{record.id}")

    async def list_documents(
        self,
        auth: AuthContext,
        *,
        status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[DocumentRecord], int]:
        async with self._database.transaction() as connection:
            await self._repository.bind_identity(connection, auth, issuer=self._settings.jwt_issuer)
            return await self._repository.list(
                connection, user_id=auth.user_id, status=status, limit=limit, offset=offset
            )

    async def get_document(self, auth: AuthContext, document_id: str) -> DocumentRecord:
        parsed = _parse_uuid(document_id)
        async with self._database.transaction() as connection:
            await self._repository.bind_identity(connection, auth, issuer=self._settings.jwt_issuer)
            record = await self._repository.get(
                connection, document_id=parsed, user_id=auth.user_id
            )
        if record is None:
            raise _not_found()
        return record

    async def delete_document(
        self, auth: AuthContext, document_id: str
    ) -> tuple[bool, DocumentRecord]:
        """Return (finished_synchronously, last known record)."""
        parsed = _parse_uuid(document_id)
        async with self._database.transaction() as connection:
            await self._repository.bind_identity(connection, auth, issuer=self._settings.jwt_issuer)
            record = await self._repository.get(
                connection, document_id=parsed, user_id=auth.user_id, include_deleting=True
            )
            if record is None:
                raise _not_found()
            already_deleting = record.status == "deleting"
            if not already_deleting:
                await self._repository.mark_deleting(
                    connection, document_id=parsed, user_id=auth.user_id
                )
                await self._repository.redact_citations(
                    connection, document_id=parsed, user_id=auth.user_id
                )
            deleting = replace(record, status="deleting")

        try:
            await self._storage.delete(bucket="documents", path=record.storage_path)
        except StorageUnavailableError as exc:
            logger.warning(
                "storage_cleanup_pending",
                extra={"event": "storage_cleanup_pending", "document_id": str(parsed)},
            )
            raise AppError(
                STORAGE_CLEANUP_CODE,
                STORAGE_CLEANUP_MESSAGE,
                status_code=503,
                headers={"Retry-After": "5"},
            ) from exc

        async with self._database.transaction() as connection:
            await self._repository.bind_identity(connection, auth, issuer=self._settings.jwt_issuer)
            await self._repository.delete(connection, document_id=parsed, user_id=auth.user_id)
        return not already_deleting, deleting

    async def retry_document(self, auth: AuthContext, document_id: str) -> DocumentRecord:
        parsed = _parse_uuid(document_id)
        async with self._database.transaction() as connection:
            await self._repository.bind_identity(connection, auth, issuer=self._settings.jwt_issuer)
            current = await self._repository.get(
                connection, document_id=parsed, user_id=auth.user_id, include_deleting=True
            )
            if current is None:
                raise _not_found()
            if current.status != "failed":
                raise AppError(
                    NOT_RETRYABLE_CODE,
                    NOT_RETRYABLE_MESSAGE,
                    status_code=409,
                    details={"status": current.status},
                )
            if current.ingestion_attempts >= self._settings.max_ingestion_attempts:
                raise AppError(
                    RETRY_LIMIT_CODE,
                    RETRY_LIMIT_MESSAGE,
                    status_code=409,
                    details={
                        "ingestionAttempts": current.ingestion_attempts,
                        "maxAttempts": self._settings.max_ingestion_attempts,
                    },
                )
            updated = await self._repository.retry(
                connection, document_id=parsed, user_id=auth.user_id
            )
        if updated is None:
            raise AppError(
                NOT_RETRYABLE_CODE,
                NOT_RETRYABLE_MESSAGE,
                status_code=409,
                details={"status": "failed"},
            )
        return updated

    async def download_url(self, auth: AuthContext, document_id: str) -> tuple[str, datetime]:
        parsed = _parse_uuid(document_id)
        async with self._database.transaction() as connection:
            await self._repository.bind_identity(connection, auth, issuer=self._settings.jwt_issuer)
            record = await self._repository.get(
                connection, document_id=parsed, user_id=auth.user_id
            )
        if record is None:
            raise _not_found()
        if record.status != "ready":
            raise AppError(
                NOT_READY_CODE,
                NOT_READY_MESSAGE,
                status_code=409,
                details={"status": record.status},
            )
        try:
            url, expires_at = await self._storage.signed_download_url(
                bucket="documents",
                path=record.storage_path,
                expires_in=self._settings.signed_url_ttl_seconds,
                download_filename=record.filename,
            )
        except StorageUnavailableError as exc:
            raise _storage_unavailable() from exc
        return url, expires_at


def _parse_uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except (ValueError, AttributeError) as exc:
        raise AppError("validation_error", "The request is invalid.", status_code=422) from exc
