"""Task 8 embedding-service tests with deterministic fake encoders."""

from __future__ import annotations

import os

import numpy as np
import pytest

from app.core.config import Settings
from app.rag.embeddings.service import EmbeddingService, EmbeddingUnavailableError, Encoder


def settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, app_env="test", **overrides)


class FakeEncoder:
    def __init__(self, vectors: list[list[float]] | None = None, *, fail: bool = False) -> None:
        self.vectors = vectors
        self.fail = fail
        self.calls: list[tuple[list[str], int, bool]] = []

    def encode(
        self, texts: list[str], *, batch_size: int, normalize_embeddings: bool
    ) -> np.ndarray:
        self.calls.append((texts, batch_size, normalize_embeddings))
        if self.fail:
            raise RuntimeError("inference failed")
        if self.vectors is not None:
            return np.array(self.vectors, dtype=np.float32)
        result = np.zeros((len(texts), 384), dtype=np.float32)
        result[:, 0] = 1.0
        return result


async def test_valid_vectors_are_normalized_and_bounded() -> None:
    encoder = FakeEncoder()
    service = EmbeddingService(settings(embedding_batch_size=7), encoder=encoder)

    vectors = await service.encode(["one", "two"])

    assert len(vectors) == 2
    assert all(len(vector) == 384 for vector in vectors)
    assert all(np.isfinite(vector).all() for vector in vectors)
    assert encoder.calls == [(["one", "two"], 7, True)]


async def test_query_uses_the_same_encoder_and_dimension() -> None:
    encoder = FakeEncoder()
    service = EmbeddingService(settings(), encoder=encoder)

    vector = await service.encode_query("what is the retention policy?")

    assert len(vector) == 384
    assert encoder.calls[0][0] == ["what is the retention policy?"]


@pytest.mark.parametrize("texts", [[], [""], ["   "], [1]])  # type: ignore[list-item]
async def test_empty_or_invalid_text_is_rejected(texts: list[str]) -> None:
    service = EmbeddingService(settings(), encoder=FakeEncoder())

    with pytest.raises(EmbeddingUnavailableError):
        await service.encode(texts)


async def test_wrong_dimension_is_rejected() -> None:
    service = EmbeddingService(settings(), encoder=FakeEncoder([[0.1] * 383]))

    with pytest.raises(EmbeddingUnavailableError):
        await service.encode(["text"])


async def test_non_finite_values_are_rejected() -> None:
    vector = [0.0] * 384
    vector[10] = float("nan")
    service = EmbeddingService(settings(), encoder=FakeEncoder([vector]))

    with pytest.raises(EmbeddingUnavailableError):
        await service.encode(["text"])


async def test_wrong_batch_size_is_rejected() -> None:
    service = EmbeddingService(settings(), encoder=FakeEncoder([[0.0] * 384]))

    with pytest.raises(EmbeddingUnavailableError):
        await service.encode(["one", "two"])


async def test_inference_failure_is_typed() -> None:
    service = EmbeddingService(settings(), encoder=FakeEncoder(fail=True))

    with pytest.raises(EmbeddingUnavailableError):
        await service.encode(["text"])


async def test_model_is_loaded_once_and_reused(monkeypatch: pytest.MonkeyPatch) -> None:
    service = EmbeddingService(settings())
    encoder = FakeEncoder()
    loads: list[int] = []

    def build() -> Encoder:
        loads.append(1)
        return encoder

    monkeypatch.setattr(service, "_build_encoder", build)

    await service.encode(["one"])
    await service.encode(["two"])

    assert len(loads) == 1
    assert service.loaded is True


async def test_model_load_failure_is_typed(monkeypatch: pytest.MonkeyPatch) -> None:
    service = EmbeddingService(settings())

    def broken() -> Encoder:
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(service, "_build_encoder", broken)

    with pytest.raises(EmbeddingUnavailableError):
        await service.encode(["text"])


@pytest.mark.skipif(
    os.environ.get("TEST_EMBEDDING_MODEL") != "1",
    reason="Set TEST_EMBEDDING_MODEL=1 to load the real pinned model",
)
async def test_real_pinned_model_produces_384_dimensions() -> None:
    service = EmbeddingService(settings(embedding_batch_size=2))

    vectors = await service.encode(["retention policy", "security policy"])

    assert len(vectors) == 2
    assert all(len(vector) == 384 for vector in vectors)
    assert all(np.isfinite(vector).all() for vector in vectors)
    assert vectors == await service.encode(["retention policy", "security policy"])


async def test_model_object_is_created_once_per_encoder(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    from types import SimpleNamespace

    from app.rag.embeddings.service import SentenceTransformerEncoder

    constructions: list[int] = []

    class FakeModel:
        def encode(self, texts: list[str], **_: object) -> np.ndarray:
            return np.zeros((len(texts), 384), dtype=np.float32)

    def fake_factory(*_: object, **__: object) -> FakeModel:
        constructions.append(1)
        return FakeModel()

    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        SimpleNamespace(SentenceTransformer=fake_factory),  # type: ignore[arg-type]
    )
    encoder = SentenceTransformerEncoder(settings())

    encoder.encode(["one"], batch_size=32, normalize_embeddings=True)
    encoder.encode(["two"], batch_size=32, normalize_embeddings=True)

    assert len(constructions) == 1
