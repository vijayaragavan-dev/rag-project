"""Backend-only Supabase Storage REST adapter.

Uses the documented Storage HTTP API through the already-approved ``httpx``
dependency. No browser credential is involved and no SDK method is invented:
the endpoints and payloads are those published by the Supabase Storage service.
The service-role secret is sent only in a server-side Authorization header and
is never logged, persisted, or returned to a client.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from urllib.parse import quote, urlencode

import httpx

from app.core.config import Settings
from app.storage.port import StorageUnavailableError, expiry_from_now

logger = logging.getLogger("app.storage")

_OBJECT_PATH_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(pdf|docx|txt)$"
)
_BUCKET_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{1,100}$")
_SIGNED_URL_KEY = "signedURL"


def _encoded_path(bucket: str, path: str) -> str:
    if not _BUCKET_PATTERN.fullmatch(bucket):
        raise StorageUnavailableError("Invalid storage bucket.")
    if not _OBJECT_PATH_PATTERN.fullmatch(path):
        raise StorageUnavailableError("Invalid storage object path.")
    return f"{quote(bucket, safe='')}/{quote(path, safe='/')}"


class SupabaseStorageAdapter:
    """Implements ``StoragePort`` against the Supabase Storage REST API."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        secret = settings.supabase_secret_key
        if settings.supabase_url is None or secret is None:
            raise StorageUnavailableError("Storage is not configured.")
        self._base_url = f"{str(settings.supabase_url).rstrip('/')}/storage/v1"
        self._secret = secret.get_secret_value()
        self._timeout = httpx.Timeout(settings.storage_timeout_seconds)
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._secret}",
            "Accept": "application/json",
        }

    def _url(self, suffix: str) -> str:
        return f"{self._base_url}/{suffix}"

    async def _request(self, method: str, url: str, json_body: dict[str, int]) -> httpx.Response:
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = await client.request(
                    method, url, headers=self._headers(), json=json_body
                )
        except (httpx.HTTPError, ValueError) as exc:
            # The exception text may quote the request URL, never its headers; it
            # is deliberately not forwarded to the caller or logged here.
            logger.warning(
                "storage_request_failed",
                extra={"event": "storage_request_failed", "error_type": type(exc).__name__},
            )
            raise StorageUnavailableError("Storage request failed.") from None
        if response.status_code >= 400:
            logger.warning(
                "storage_provider_error",
                extra={
                    "event": "storage_provider_error",
                    "status_code": response.status_code,
                },
            )
            raise StorageUnavailableError("Storage provider rejected the request.")
        return response

    async def upload(self, *, bucket: str, path: str, content: bytes, content_type: str) -> None:
        encoded = _encoded_path(bucket, path)
        headers = self._headers()
        headers["Content-Type"] = content_type
        headers["x-upsert"] = "false"
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = await client.post(
                    self._url(f"object/{encoded}"),
                    headers=headers,
                    content=content,
                )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning(
                "storage_upload_failed",
                extra={"event": "storage_upload_failed", "error_type": type(exc).__name__},
            )
            raise StorageUnavailableError("Storage upload failed.") from None
        if response.status_code >= 400:
            logger.warning(
                "storage_provider_error",
                extra={"event": "storage_provider_error", "status_code": response.status_code},
            )
            raise StorageUnavailableError("Storage provider rejected the upload.")

    async def download(self, *, bucket: str, path: str) -> bytes:
        encoded = _encoded_path(bucket, path)
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = await client.get(self._url(f"object/{encoded}"), headers=self._headers())
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning(
                "storage_download_failed",
                extra={"event": "storage_download_failed", "error_type": type(exc).__name__},
            )
            raise StorageUnavailableError("Storage download failed.") from None
        if response.status_code >= 400:
            raise StorageUnavailableError("Storage object is unavailable.")
        return response.content

    async def delete(self, *, bucket: str, path: str) -> None:
        encoded = _encoded_path(bucket, path)
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
                transport=self._transport,
            ) as client:
                response = await client.delete(
                    self._url(f"object/{encoded}"), headers=self._headers()
                )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning(
                "storage_delete_failed",
                extra={"event": "storage_delete_failed", "error_type": type(exc).__name__},
            )
            raise StorageUnavailableError("Storage delete failed.") from None
        # A missing object is an acceptable outcome for the deletion workflow.
        if response.status_code >= 400 and response.status_code != 404:
            logger.warning(
                "storage_provider_error",
                extra={"event": "storage_provider_error", "status_code": response.status_code},
            )
            raise StorageUnavailableError("Storage provider rejected the delete.")

    async def signed_download_url(
        self,
        *,
        bucket: str,
        path: str,
        expires_in: int,
        download_filename: str,
    ) -> tuple[str, datetime]:
        encoded = _encoded_path(bucket, path)
        response = await self._request(
            "POST",
            self._url(f"object/sign/{encoded}"),
            json_body={"expiresIn": expires_in},
        )
        try:
            payload = response.json()
            signed = payload[_SIGNED_URL_KEY]
            if not isinstance(signed, str) or not signed:
                raise ValueError("bad signedURL")
        except (ValueError, KeyError, TypeError) as exc:
            raise StorageUnavailableError("Storage returned no signed URL.") from exc

        url = signed if signed.startswith("http") else f"{self._base_url}{signed}"
        # Storage uses ?download=<name> to attach a Content-Disposition header.
        separator = "&" if "?" in url else "?"
        url = f"{url}{separator}{urlencode({'download': download_filename})}"
        return url, expiry_from_now(expires_in)
