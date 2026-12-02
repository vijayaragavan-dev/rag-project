"""Public document API schemas. Internal fields never appear here."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, alias_generators, field_validator

from app.db.repositories.documents import DocumentRecord

_CAMEL = ConfigDict(alias_generator=alias_generators.to_camel, populate_by_name=True)


class DocumentResponse(BaseModel):
    model_config = _CAMEL

    id: UUID
    filename: str
    mime_type: str
    size_bytes: int
    page_count: int | None
    status: str
    error_code: str | None
    error_message: str | None
    ingestion_attempts: int
    chunk_count: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: DocumentRecord) -> DocumentResponse:
        return cls(
            id=record.id,
            filename=record.filename,
            mime_type=record.mime_type,
            size_bytes=record.size_bytes,
            page_count=record.page_count,
            status=record.status,
            error_code=record.error_code,
            error_message=record.error_message,
            ingestion_attempts=record.ingestion_attempts,
            chunk_count=record.chunk_count,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class DocumentListResponse(BaseModel):
    model_config = _CAMEL

    items: list[DocumentResponse]
    total: int
    limit: int
    offset: int


class DocumentStatus(str):
    """Allowed status filter values."""

    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


StatusFilter = Annotated[
    str,
    Field(pattern="^(pending|processing|ready|failed)$"),
]
Limit = Annotated[int, Field(ge=1, le=100)]
Offset = Annotated[int, Field(ge=0, le=10_000)]


class DeleteAccepted(BaseModel):
    model_config = _CAMEL

    document_id: UUID
    status: str = "deleting"


class DuplicateDetails(BaseModel):
    model_config = _CAMEL

    document_id: UUID
    status: str


class RetryConflictDetails(BaseModel):
    model_config = _CAMEL

    status: str | None = None
    ingestion_attempts: int | None = None
    max_attempts: int | None = None


class UploadValidation:
    """Filename and upload validation shared by the upload endpoint."""

    ALLOWED_EXTENSIONS: dict[str, str] = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "txt": "text/plain",
    }

    @classmethod
    def sanitize_filename(cls, raw: str) -> str:
        import unicodedata

        name = unicodedata.normalize("NFC", raw).replace("\\", "/").rsplit("/", 1)[-1]
        name = "".join(character for character in name if ord(character) >= 32)
        name = name.strip().strip(".")
        if not name or len(name) > 255:
            raise ValueError("invalid filename")
        return name

    @classmethod
    def canonical_mime(cls, filename: str) -> str:
        extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        mime = cls.ALLOWED_EXTENSIONS.get(extension)
        if mime is None:
            raise ValueError("unsupported extension")
        return mime


class UploadCreate(BaseModel):
    """Metadata accepted for a metadata-only document creation in tests."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    mime_type: str
    size_bytes: int = Field(gt=0)
    content_hash: str = Field(pattern="^[0-9a-f]{64}$")

    @field_validator("filename")
    @classmethod
    def _validate_filename(cls, value: str) -> str:
        return UploadValidation.sanitize_filename(value)
