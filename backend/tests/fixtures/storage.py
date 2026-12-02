"""In-memory Storage test double. It never contacts Supabase."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.storage.port import StorageUnavailableError, expiry_from_now


@dataclass
class FakeStorage:
    objects: dict[tuple[str, str], bytes] = field(default_factory=dict)
    calls: list[tuple[str, str, str]] = field(default_factory=list)
    fail_upload: bool = False
    fail_delete: bool = False
    fail_signing: bool = False

    async def upload(self, *, bucket: str, path: str, content: bytes, content_type: str) -> None:
        self.calls.append(("upload", bucket, path))
        if self.fail_upload:
            raise StorageUnavailableError("fake upload failure")
        self.objects[(bucket, path)] = content

    async def download(self, *, bucket: str, path: str) -> bytes:
        self.calls.append(("download", bucket, path))
        content = self.objects.get((bucket, path))
        if content is None:
            raise StorageUnavailableError("fake object missing")
        return content

    async def delete(self, *, bucket: str, path: str) -> None:
        self.calls.append(("delete", bucket, path))
        if self.fail_delete:
            raise StorageUnavailableError("fake delete failure")
        self.objects.pop((bucket, path), None)

    async def signed_download_url(
        self,
        *,
        bucket: str,
        path: str,
        expires_in: int,
        download_filename: str,
    ) -> tuple[str, datetime]:
        self.calls.append(("sign", bucket, path))
        if self.fail_signing:
            raise StorageUnavailableError("fake signing failure")
        if (bucket, path) not in self.objects:
            raise StorageUnavailableError("fake missing object")
        return (
            f"https://storage.test.local/object?token=fake&expires={expires_in}",
            expiry_from_now(expires_in),
        )
