"""Ingestion use case: claim, process, embed, persist, and finalize."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.auth.context import AuthContext
from app.core.config import Settings
from app.core.errors import AppError
from app.db.claims import set_request_claims
from app.db.client import Database
from app.db.repositories.chunks import ChunkRepository
from app.db.repositories.documents import DocumentRecord, DocumentRepository
from app.rag.embeddings.service import EmbeddingService, EmbeddingUnavailableError
from app.rag.ingestion.errors import ProcessingError
from app.rag.ingestion.models import ProcessedDocument
from app.rag.ingestion.pipeline import process_document

logger = logging.getLogger("app.ingestion")


@dataclass(frozen=True, slots=True)
class IngestionResult:
    record: DocumentRecord
    processed: ProcessedDocument
    chunks_written: int
    aborted: bool = False


class IngestionService:
    def __init__(
        self,
        *,
        worker_database: Database,
        documents: DocumentRepository,
        chunks: ChunkRepository,
        embeddings: EmbeddingService,
        settings: Settings,
    ) -> None:
        self._database = worker_database
        self._documents = documents
        self._chunks = chunks
        self._embeddings = embeddings
        self._settings = settings

    async def ingest(
        self, auth: AuthContext, *, document_id: uuid.UUID, content: bytes
    ) -> IngestionResult:
        async with self._database.transaction() as connection:
            await set_request_claims(connection, auth, issuer=self._settings.jwt_issuer)
            document = await self._documents.get(
                connection, document_id=document_id, user_id=auth.user_id
            )
            if document is None:
                raise AppError(
                    "document_not_found",
                    "The requested document does not exist.",
                    status_code=404,
                )
            claimed = await self._documents.increment_attempt(
                connection, document_id=document_id, user_id=auth.user_id
            )
        if claimed is None:
            raise AppError(
                "document_not_retryable",
                "Only failed documents can be retried.",
                status_code=409,
            )

        try:
            processed = process_document(
                content=content,
                filename=document.filename,
                mime_type=document.mime_type,
                settings=self._settings,
            )
            vectors = await self._embeddings.encode([chunk.content for chunk in processed.chunks])
        except (ProcessingError, EmbeddingUnavailableError) as exc:
            code = exc.code if isinstance(exc, ProcessingError) else "embedding_failed"
            message = exc.message if isinstance(exc, ProcessingError) else "Embedding failed."
            async with self._database.transaction() as connection:
                await set_request_claims(connection, auth, issuer=self._settings.jwt_issuer)
                failed = await self._documents.fail_document(
                    connection,
                    document_id=document_id,
                    user_id=auth.user_id,
                    error_code=code,
                    error_message=message[:500],
                )
            if failed is None:
                raise AppError(
                    "database_unavailable",
                    "The service is temporarily unavailable.",
                    status_code=503,
                ) from None
            raise AppError(code, message, status_code=422) from None

        async with self._database.transaction() as connection:
            await set_request_claims(connection, auth, issuer=self._settings.jwt_issuer)
            current = await self._documents.get(
                connection, document_id=document_id, user_id=auth.user_id
            )
            if current is None or current.status != "processing":
                # The document was deleted or superseded while work was in flight.
                logger.warning(
                    "ingestion_aborted",
                    extra={
                        "event": "ingestion_aborted",
                        "document_id": str(document_id),
                    },
                )
                return IngestionResult(
                    record=current or claimed,
                    processed=processed,
                    chunks_written=0,
                    aborted=True,
                )
            await self._chunks.delete_for_document(
                connection, document_id=document_id, user_id=auth.user_id
            )
            written = await self._chunks.insert_many(
                connection,
                document_id=document_id,
                user_id=auth.user_id,
                chunks=list(processed.chunks),
                embeddings=vectors,
                model=self._settings.embedding_model,
                revision=self._settings.embedding_model_revision,
            )
            final = await self._documents.complete_document(
                connection,
                document_id=document_id,
                user_id=auth.user_id,
                chunk_count=written,
                page_count=processed.page_count,
            )
        if final is None:
            raise AppError(
                "database_unavailable",
                "The service is temporarily unavailable.",
                status_code=503,
            )
        return IngestionResult(record=final, processed=processed, chunks_written=written)


class IngestionScheduler:
    """Bounded, in-process ingestion tasks with per-document deduplication.

    FastAPI BackgroundTasks are sufficient for this single-instance scope: tasks
    are capped, deduplicated by document, and cancelled on shutdown. A durable
    queue would be required only for multi-instance or crash-resume guarantees.
    """

    def __init__(
        self,
        *,
        database_factory: Callable[[], Database],
        storage_factory: Callable[[], object],
        embeddings_factory: Callable[[], EmbeddingService],
        settings: Settings,
        max_concurrent: int = 2,
    ) -> None:
        self._database_factory = database_factory
        self._storage_factory = storage_factory
        self._embeddings_factory = embeddings_factory
        self._settings = settings
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._tasks: dict[uuid.UUID, asyncio.Task[None]] = {}

    @property
    def active_count(self) -> int:
        return len(self._tasks)

    def schedule(self, auth: AuthContext, document_id: uuid.UUID, content: bytes) -> bool:
        if document_id in self._tasks:
            return False
        task = asyncio.create_task(self._run(auth, document_id, content))
        self._tasks[document_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(document_id, None))
        return True

    async def _run(self, auth: AuthContext, document_id: uuid.UUID, content: bytes) -> None:
        async with self._semaphore:
            service = IngestionService(
                worker_database=self._database_factory(),
                documents=DocumentRepository(),
                chunks=ChunkRepository(self._settings.embedding_dimension),
                embeddings=self._embeddings_factory(),
                settings=self._settings,
            )
            try:
                result = await service.ingest(auth, document_id=document_id, content=content)
                logger.info(
                    "ingestion_scheduled_complete",
                    extra={
                        "event": "ingestion_scheduled_complete",
                        "document_id": str(document_id),
                        "chunks": result.chunks_written,
                        "aborted": result.aborted,
                    },
                )
            except AppError as exc:
                logger.warning(
                    "ingestion_scheduled_failed",
                    extra={
                        "event": "ingestion_scheduled_failed",
                        "document_id": str(document_id),
                        "code": exc.code,
                    },
                )
            except Exception as exc:
                logger.error(
                    "ingestion_scheduled_error",
                    extra={
                        "event": "ingestion_scheduled_error",
                        "document_id": str(document_id),
                        "error_type": type(exc).__name__,
                    },
                )

    async def recover(self, *, limit: int = 20) -> int:
        """Reschedule pending documents left behind by a process restart."""
        database = self._database_factory()
        async with database.transaction() as connection:
            rows = await DocumentRepository().list_pending_for_recovery(connection, limit=limit)
        scheduled = 0
        for row in rows:
            if row.id in self._tasks:
                continue
            auth = AuthContext(
                user_id=row.user_id,
                role="authenticated",
                exp=datetime.now(tz=UTC).replace(year=2030),
            )
            storage = self._storage_factory()
            try:
                content = await storage.download(  # type: ignore[attr-defined]
                    bucket="documents", path=row.storage_path
                )
            except Exception as exc:
                logger.warning(
                    "recovery_object_unavailable",
                    extra={
                        "event": "recovery_object_unavailable",
                        "document_id": str(row.id),
                        "error_type": type(exc).__name__,
                    },
                )
                continue
            if self.schedule(auth, row.id, content):
                scheduled += 1
        return scheduled

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
