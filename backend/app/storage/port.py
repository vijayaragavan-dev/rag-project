"""Provider-neutral storage port.

The business layer knows only this interface. A real Supabase adapter and an
in-memory fake both implement it; no provider SDK type crosses this boundary.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable
from uuid import UUID


class StorageError(Exception):
    """Base class for provider failures; never exposed to clients."""


class StorageUnavailableError(StorageError):
    """The provider could not be reached or rejected the operation."""


def object_path(user_id: UUID, document_id: UUID, object_id: UUID, extension: str) -> str:
    """Build the required private object key; the only path format accepted."""
    if extension not in {"pdf", "docx", "txt"}:
        raise ValueError("unsupported storage extension")
    return f"{user_id}/{document_id}/{object_id}.{extension}"


def expiry_from_now(ttl_seconds: int) -> datetime:
    return datetime.now(tz=UTC) + timedelta(seconds=ttl_seconds)


@runtime_checkable
class StoragePort(Protocol):
    async def upload(
        self,
        *,
        bucket: str,
        path: str,
        content: bytes,
        content_type: str,
    ) -> None:
        """Store one object; the path must already be validated by the caller."""
        ...

    async def download(self, *, bucket: str, path: str) -> bytes:
        """Return the object bytes for backend-side processing."""
        ...

    async def delete(self, *, bucket: str, path: str) -> None:
        """Delete one object. A missing object is treated as success."""
        ...

    async def signed_download_url(
        self,
        *,
        bucket: str,
        path: str,
        expires_in: int,
        download_filename: str,
    ) -> tuple[str, datetime]:
        """Return a short-lived URL and its exact expiry timestamp."""
        ...
