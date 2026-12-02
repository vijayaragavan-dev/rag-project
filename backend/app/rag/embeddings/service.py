"""Lazy, CPU-only local embedding generation with strict validation."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

import numpy as np

from app.core.config import Settings

logger = logging.getLogger("app.embeddings")


class EmbeddingUnavailableError(Exception):
    """The model could not be loaded or inference failed."""


class Encoder(Protocol):
    def encode(
        self, texts: list[str], *, batch_size: int, normalize_embeddings: bool
    ) -> np.ndarray: ...


class SentenceTransformerEncoder:
    """Loads the approved model at its pinned revision on first use."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._model: Any | None = None

    def encode(
        self, texts: list[str], *, batch_size: int, normalize_embeddings: bool
    ) -> np.ndarray:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(
                self._settings.embedding_model,
                revision=self._settings.embedding_model_revision,
                device="cpu",
            )
        return self._model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=normalize_embeddings,
            convert_to_numpy=True,
        )


class EmbeddingService:
    """One model instance per process, created lazily and reused."""

    def __init__(self, settings: Settings, *, encoder: Encoder | None = None) -> None:
        self._settings = settings
        self._encoder = encoder
        self._load_count = 0

    @property
    def loaded(self) -> bool:
        return self._encoder is not None

    async def encode(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            raise EmbeddingUnavailableError("No text was supplied for embedding.")
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise EmbeddingUnavailableError("Empty text cannot be embedded.")

        encoder = self._encoder
        if encoder is None:
            try:
                encoder = await asyncio.to_thread(self._build_encoder)
            except Exception as exc:
                logger.warning(
                    "embedding_model_load_failed",
                    extra={
                        "event": "embedding_model_load_failed",
                        "error_type": type(exc).__name__,
                    },
                )
                raise EmbeddingUnavailableError(
                    "The embedding model could not be loaded."
                ) from None
            self._encoder = encoder

        try:
            vectors = await asyncio.to_thread(
                encoder.encode,
                texts,
                batch_size=self._settings.embedding_batch_size,
                normalize_embeddings=True,
            )
        except Exception as exc:
            logger.warning(
                "embedding_inference_failed",
                extra={"event": "embedding_inference_failed", "error_type": type(exc).__name__},
            )
            raise EmbeddingUnavailableError("Embedding inference failed.") from None

        result: list[list[float]] = []
        for vector in np.asarray(vectors, dtype=np.float64):
            if vector.ndim != 1 or vector.shape[0] != self._settings.embedding_dimension:
                raise EmbeddingUnavailableError("The embedding dimension is invalid.")
            if not np.all(np.isfinite(vector)):
                raise EmbeddingUnavailableError("The embedding contains non-finite values.")
            result.append([float(value) for value in vector])
        if len(result) != len(texts):
            raise EmbeddingUnavailableError("The encoder returned the wrong batch size.")
        return result

    async def encode_query(self, text: str) -> list[float]:
        vectors = await self.encode([text])
        return vectors[0]

    def _build_encoder(self) -> Encoder:
        self._load_count += 1
        return SentenceTransformerEncoder(self._settings)
