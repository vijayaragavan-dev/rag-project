"""Orchestration: retrieved evidence -> bounded prompt -> Gemini -> validation."""

from __future__ import annotations

import time
from dataclasses import dataclass

from app.core.config import Settings
from app.rag.generation.citations import VerifiedCitation, validate_answer
from app.rag.generation.errors import (
    InvalidCitationError,
)
from app.rag.generation.gemini import TextGenerator
from app.rag.generation.prompt import build_prompt
from app.rag.retrieval.service import RetrievalResult

INSUFFICIENT_ANSWER = (
    "The available documents do not contain enough information to answer this question."
)
STRICTER_SUFFIX = (
    "\n\nIMPORTANT: Your previous answer could not be validated. Cite ONLY the "
    "supplied [S<n>] labels, and do not invent any other label or source detail."
)


def _is_insufficient(answer: str) -> bool:
    """Recognize the model's honest refusal without requiring a citation."""
    return " ".join(answer.split()).casefold() == INSUFFICIENT_ANSWER.casefold()


def _insufficient_result(*, context_tokens: int, attempts: int, latency_ms: int) -> AnswerResult:
    return AnswerResult(
        answer=INSUFFICIENT_ANSWER,
        citations=(),
        insufficient_evidence=True,
        answer_generated=False,
        model=None,
        input_tokens=None,
        output_tokens=None,
        total_tokens=None,
        context_tokens=context_tokens,
        attempts=attempts,
        latency_ms=latency_ms,
    )


@dataclass(frozen=True, slots=True)
class AnswerResult:
    answer: str
    citations: tuple[VerifiedCitation, ...]
    insufficient_evidence: bool
    answer_generated: bool
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    context_tokens: int
    attempts: int
    latency_ms: int


class GroundingService:
    def __init__(self, *, generator: TextGenerator, settings: Settings) -> None:
        self._generator = generator
        self._settings = settings

    async def generate(self, retrieval: RetrievalResult) -> AnswerResult:
        if retrieval.insufficient_evidence:
            return _insufficient_result(
                context_tokens=retrieval.context_tokens, attempts=0, latency_ms=0
            )

        prompt = build_prompt(retrieval, settings=self._settings)
        valid = {chunk.citation_id: chunk for chunk in prompt.chunks}
        started = time.monotonic()

        def latency() -> int:
            return int((time.monotonic() - started) * 1000)

        result = await self._generator.generate(
            system=prompt.system,
            user_content=prompt.user_content,
            temperature=self._settings.gemini_temperature,
            max_output_tokens=self._settings.gemini_max_output_tokens,
            timeout_seconds=self._settings.gemini_timeout_seconds,
        )
        if _is_insufficient(result.text):
            return _insufficient_result(
                context_tokens=prompt.context_tokens,
                attempts=result.attempts,
                latency_ms=latency(),
            )

        first_attempts = result.attempts
        try:
            citations = validate_answer(
                result.text,
                valid,
                max_snippet_chars=self._settings.max_citation_snippet_chars,
            )
        except InvalidCitationError:
            result = await self._generator.generate(
                system=prompt.system,
                user_content=prompt.user_content + STRICTER_SUFFIX,
                temperature=self._settings.gemini_temperature,
                max_output_tokens=self._settings.gemini_max_output_tokens,
                timeout_seconds=self._settings.gemini_timeout_seconds,
            )
            if _is_insufficient(result.text):
                return _insufficient_result(
                    context_tokens=prompt.context_tokens,
                    attempts=first_attempts + result.attempts,
                    latency_ms=latency(),
                )
            citations = validate_answer(
                result.text,
                valid,
                max_snippet_chars=self._settings.max_citation_snippet_chars,
            )

        return AnswerResult(
            answer=result.text.strip(),
            citations=tuple(citations),
            insufficient_evidence=False,
            answer_generated=True,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            total_tokens=result.total_tokens,
            context_tokens=prompt.context_tokens,
            attempts=first_attempts + result.attempts,
            latency_ms=latency(),
        )
