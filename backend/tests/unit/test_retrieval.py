"""Task 9 retrieval stage tests with deterministic fakes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pytest

from app.auth.context import AuthContext
from app.core.config import Settings
from app.core.errors import AppError
from app.rag.embeddings.service import EmbeddingService
from app.rag.retrieval.service import RetrievalService, assemble_context, validate_row

TOKEN = "a" * 64


class OneEncoder:
    def encode(
        self, texts: list[str], *, batch_size: int, normalize_embeddings: bool
    ) -> np.ndarray:
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        vectors[:, 0] = 1.0
        return vectors


class RecordingRepository:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows
        self.calls: list[dict[str, object]] = []

    async def search(self, connection: Any, **kwargs: object) -> list[dict[str, object]]:
        self.calls.append(kwargs)
        return self.rows


class RecordingConnection:
    def __init__(self) -> None:
        self.statements: list[str] = []
        self.parameters: list[dict[str, object]] = []

    async def execute(self, statement: Any, parameters: dict[str, object]) -> Any:
        self.statements.append(str(statement))
        self.parameters.append(parameters)


class FakeDatabase:
    def __init__(self, connection: RecordingConnection) -> None:
        self.connection = connection

    def transaction(self) -> Any:
        captured = self.connection

        class Context:
            async def __aenter__(inner: Any) -> Any:
                return captured

            async def __aexit__(inner: Any, *args: object) -> None:
                return None

        return Context()


def settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, app_env="test", **overrides)


def auth() -> AuthContext:
    return AuthContext(
        user_id=uuid.uuid4(), role="authenticated", exp=datetime(2030, 1, 1, tzinfo=UTC)
    )


def row(
    score: float = 0.9,
    *,
    index: int = 0,
    content: str = "relevant text",
    document_id: uuid.UUID | None = None,
) -> dict[str, object]:
    return {
        "chunk_id": uuid.uuid4(),
        "document_id": document_id or uuid.uuid4(),
        "document_name": "policy.pdf",
        "chunk_index": index,
        "content": content,
        "token_count": 3,
        "page_start": 1,
        "page_end": 1,
        "section": "Retention",
        "similarity": score,
        "content_hash": TOKEN,
    }


async def test_valid_row_is_converted_to_a_citation() -> None:
    chunk = validate_row(row(0.81234))

    assert chunk.score == 0.8123
    assert chunk.page_start == 1 and chunk.page_end == 1
    assert chunk.section == "Retention"
    assert chunk.content_hash == TOKEN


@pytest.mark.parametrize(
    "field,value",
    [
        ("chunk_id", "not-a-uuid"),
        ("document_name", ""),
        ("content", ""),
        ("token_count", 999),
        ("similarity", 2.0),
        ("content_hash", "bad"),
        ("page_end", None),
        ("page_end", 0),
    ],
)
async def test_invalid_rows_are_rejected(field: str, value: object) -> None:
    data = row()
    data[field] = value
    with pytest.raises(ValueError):
        validate_row(data)


async def test_service_embeds_searches_and_assigns_citations() -> None:
    connection = RecordingConnection()
    repository = RecordingRepository([row(0.9), row(0.8, index=1)])
    service = RetrievalService(
        database=FakeDatabase(connection),  # type: ignore[arg-type]
        embeddings=EmbeddingService(settings(), encoder=OneEncoder()),
        repository=repository,  # type: ignore[arg-type]
        settings=settings(),
    )

    result = await service.retrieve(auth(), question="retention?")

    assert len(result.chunks) == 2
    assert [chunk.citation_id for chunk in result.chunks] == ["S1", "S2"]
    # Context is below the 40-token minimum, so it is insufficient evidence.
    assert result.insufficient_evidence is True
    assert "[S1]" in result.context
    assert "answer" not in result.context
    assert repository.calls[0]["top_k"] == 8
    assert repository.calls[0]["min_similarity"] == 0.30
    assert any("set_config" in statement for statement in connection.statements)
    assert repository.calls[0]["ef_search"] == 100


async def test_duplicates_are_removed_and_context_budget_is_bounded() -> None:
    document_id = uuid.uuid4()
    repository = RecordingRepository(
        [
            row(0.9, content="x" * 2000, document_id=document_id),
            row(0.9, content="x" * 2000, document_id=document_id),
            row(0.7, content="short", document_id=document_id, index=1),
        ]
    )
    service = RetrievalService(
        database=FakeDatabase(RecordingConnection()),  # type: ignore[arg-type]
        embeddings=EmbeddingService(settings(), encoder=OneEncoder()),
        repository=repository,  # type: ignore[arg-type]
        settings=settings(context_max_tokens=6000),
    )

    result = await service.retrieve(auth(), question="q")

    assert result.chunks_found == 3
    assert len(result.chunks) == 2  # exact duplicate (document, index) removed


async def test_context_budget_drops_oversized_blocks() -> None:
    repository = RecordingRepository([row(0.9, content="x" * 2000), row(0.7, content="short")])
    service = RetrievalService(
        database=FakeDatabase(RecordingConnection()),  # type: ignore[arg-type]
        embeddings=EmbeddingService(settings(), encoder=OneEncoder()),
        repository=repository,  # type: ignore[arg-type]
        settings=settings(context_max_tokens=100),
    )

    result = await service.retrieve(auth(), question="q")

    assert result.context_tokens <= 100
    assert len(result.chunks) == 1  # the oversized top-ranked block was dropped
    assert result.chunks_found == 2


async def test_empty_results_are_insufficient_evidence() -> None:
    service = RetrievalService(
        database=FakeDatabase(RecordingConnection()),  # type: ignore[arg-type]
        embeddings=EmbeddingService(settings(), encoder=OneEncoder()),
        repository=RecordingRepository([]),  # type: ignore[arg-type]
        settings=settings(),
    )

    result = await service.retrieve(auth(), question="unknown")

    assert result.chunks == ()
    assert result.context == ""
    assert result.insufficient_evidence is True


async def test_question_validation() -> None:
    service = RetrievalService(
        database=FakeDatabase(RecordingConnection()),  # type: ignore[arg-type]
        embeddings=EmbeddingService(settings(), encoder=OneEncoder()),
        repository=RecordingRepository([]),  # type: ignore[arg-type]
        settings=settings(max_question_chars=10),
    )

    with pytest.raises(AppError):
        await service.retrieve(auth(), question="x" * 20)


def test_assemble_context_assigns_contiguous_labels() -> None:
    chunks = [validate_row(row(0.9)), validate_row(row(0.8, index=1))]
    selected, context, tokens = assemble_context(chunks, max_tokens=6000)
    assert len(selected) == 2

    assert "[S1]" in context and "[S2]" in context
    assert tokens > 0
