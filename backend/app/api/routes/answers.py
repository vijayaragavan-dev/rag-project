"""Authenticated grounded-answer endpoint. Retrieval is reused from Task 9."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.routes.retrieval import RetrievalServiceDep
from app.auth.deps import AuthContextDep
from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import get_request_id
from app.rag.generation.errors import (
    GenerationConfigurationError,
    GenerationFailedError,
    GenerationTimeoutError,
    GenerationUnavailableError,
    InvalidCitationError,
)
from app.rag.generation.gemini import TextGenerator
from app.rag.generation.service import GroundingService
from app.schemas.answers import AnswerRequest, AnswerResponse, build_response

logger = logging.getLogger("app.generation")

router = APIRouter(prefix="/answers", tags=["answers"])


def get_grounding_service(request: Request) -> GroundingService:
    settings = request.app.state.settings
    generator = getattr(request.app.state, "generator", None)
    if not isinstance(settings, Settings) or not isinstance(generator, TextGenerator):
        raise AppError(
            "generation_unavailable",
            "Answer generation is temporarily unavailable.",
            status_code=503,
            headers={"Retry-After": "5"},
        )
    return GroundingService(generator=generator, settings=settings)


GroundingServiceDep = Annotated[GroundingService, Depends(get_grounding_service)]


@router.post("", response_model=AnswerResponse)
async def generate_answer(
    payload: AnswerRequest,
    service: GroundingServiceDep,
    retrieval_service: RetrievalServiceDep,
    auth: AuthContextDep,
) -> AnswerResponse:
    document_ids = list(dict.fromkeys(payload.document_ids)) if payload.document_ids else None
    retrieved = await retrieval_service.retrieve(
        auth, question=payload.question, document_ids=document_ids
    )
    try:
        result = await service.generate(retrieved)
    except InvalidCitationError as exc:
        raise AppError(
            "generation_invalid_citation",
            "The answer could not be validated against the sources.",
            status_code=502,
            details=None,
        ) from exc
    except GenerationTimeoutError as exc:
        raise AppError(
            "generation_timeout",
            "Answer generation timed out.",
            status_code=504,
        ) from exc
    except GenerationConfigurationError as exc:
        raise AppError(
            "generation_configuration_error",
            "The answer could not be generated.",
            status_code=500,
        ) from exc
    except GenerationUnavailableError as exc:
        raise AppError(
            "generation_unavailable",
            "Answer generation is temporarily unavailable.",
            status_code=503,
            headers={"Retry-After": "5"},
        ) from exc
    except GenerationFailedError as exc:
        raise AppError(
            "generation_failed",
            "The answer could not be generated.",
            status_code=502,
        ) from exc
    return build_response(result, request_id=get_request_id() or "")
