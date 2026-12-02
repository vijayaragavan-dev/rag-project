"""Protected retrieval endpoint. Returns context only; no answer generation."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_database
from app.auth.deps import AuthContextDep
from app.core.config import Settings
from app.db.client import Database
from app.db.repositories.retrieval import RetrievalRepository
from app.rag.embeddings.service import EmbeddingService
from app.rag.retrieval.service import RetrievalService
from app.schemas.retrieval import RetrievalRequest, RetrievalResponse

router = APIRouter(prefix="/retrieval", tags=["retrieval"])


def get_retrieval_service(
    request: Request,
    database: Annotated[Database, Depends(get_database)],
) -> RetrievalService:
    settings = request.app.state.settings
    embeddings = getattr(request.app.state, "embeddings", None)
    if not isinstance(settings, Settings) or not isinstance(embeddings, EmbeddingService):
        from app.core.errors import AppError

        raise AppError(
            "retrieval_failed",
            "Document retrieval is temporarily unavailable.",
            status_code=503,
        )
    return RetrievalService(
        database=database,
        embeddings=embeddings,
        repository=RetrievalRepository(),
        settings=settings,
    )


RetrievalServiceDep = Annotated[RetrievalService, Depends(get_retrieval_service)]


@router.post("", response_model=RetrievalResponse)
async def retrieve(
    payload: RetrievalRequest,
    service: RetrievalServiceDep,
    auth: AuthContextDep,
) -> RetrievalResponse:
    document_ids = list(dict.fromkeys(payload.document_ids)) if payload.document_ids else None
    result = await service.retrieve(auth, question=payload.question, document_ids=document_ids)
    return RetrievalResponse.from_result(result)
