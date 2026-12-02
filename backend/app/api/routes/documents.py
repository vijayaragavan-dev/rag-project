"""Document management routes. All business logic lives in the service."""

from __future__ import annotations

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from app.api.deps import get_database
from app.auth.deps import AuthContextDep
from app.core.config import Settings
from app.core.errors import AppError
from app.db.client import Database
from app.db.repositories.documents import DocumentRepository
from app.schemas.documents import (
    DocumentListResponse,
    DocumentResponse,
    Limit,
    Offset,
)
from app.services.documents import DocumentService
from app.services.ingestion import IngestionScheduler
from app.storage.port import StoragePort

logger = logging.getLogger("app.documents")

router = APIRouter(prefix="/documents", tags=["documents"])


def get_document_service(
    request: Request,
    database: Annotated[Database, Depends(get_database)],
) -> DocumentService:
    settings = request.app.state.settings
    storage = getattr(request.app.state, "storage", None)
    if not isinstance(settings, Settings) or not isinstance(storage, StoragePort):
        raise AppError(
            "storage_unavailable",
            "File storage is temporarily unavailable.",
            status_code=503,
        )
    return DocumentService(
        database=database,
        repository=DocumentRepository(),
        storage=storage,
        settings=settings,
    )


DocumentServiceDep = Annotated[DocumentService, Depends(get_document_service)]


def get_ingestion_scheduler(request: Request) -> IngestionScheduler | None:
    scheduler = getattr(request.app.state, "ingestion_scheduler", None)
    return scheduler if isinstance(scheduler, IngestionScheduler) else None


IngestionSchedulerDep = Annotated[IngestionScheduler | None, Depends(get_ingestion_scheduler)]


@router.post("", status_code=201, response_model=DocumentResponse)
async def upload_document(
    response: Response,
    service: DocumentServiceDep,
    auth: AuthContextDep,
    scheduler: IngestionSchedulerDep,
    file: Annotated[UploadFile, File()],
) -> DocumentResponse:
    settings: Settings = service.settings
    max_bytes = settings.max_upload_mb * 1024 * 1024
    content = await file.read(max_bytes + 1)
    result = await service.create(
        auth,
        filename=file.filename or "",
        mime_type=file.content_type or "",
        content=content,
    )
    response.headers["Location"] = result.location
    if scheduler is not None and result.record.status == "pending":
        scheduler.schedule(auth, uuid.UUID(str(result.record.id)), content)
    return DocumentResponse.from_record(result.record)


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    service: DocumentServiceDep,
    auth: AuthContextDep,
    limit: Annotated[Limit, Query()] = 20,
    offset: Annotated[Offset, Query()] = 0,
    status: Annotated[str | None, Query(pattern="^(pending|processing|ready|failed)$")] = None,
) -> DocumentListResponse:
    items, total = await service.list_documents(auth, status=status, limit=limit, offset=offset)
    return DocumentListResponse(
        items=[DocumentResponse.from_record(record) for record in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: str,
    service: DocumentServiceDep,
    auth: AuthContextDep,
) -> DocumentResponse:
    return DocumentResponse.from_record(await service.get_document(auth, document_id))


@router.delete("/{document_id}", status_code=204, response_model=None)
async def delete_document(
    document_id: str,
    service: DocumentServiceDep,
    auth: AuthContextDep,
) -> Response:
    finished, record = await service.delete_document(auth, document_id)
    if finished:
        return Response(status_code=204)
    return JSONResponse(
        status_code=202,
        content={"documentId": str(record.id), "status": "deleting"},
    )


@router.post("/{document_id}/retry", status_code=202, response_model=DocumentResponse)
async def retry_document(
    document_id: str,
    service: DocumentServiceDep,
    auth: AuthContextDep,
) -> DocumentResponse:
    return DocumentResponse.from_record(await service.retry_document(auth, document_id))


@router.get("/{document_id}/download-url")
async def download_url(
    document_id: str,
    service: DocumentServiceDep,
    auth: AuthContextDep,
) -> dict[str, object]:
    url, expires_at = await service.download_url(auth, document_id)
    return {"url": url, "expiresAt": expires_at.isoformat()}
