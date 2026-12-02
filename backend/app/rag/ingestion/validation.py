"""Cheap, bounded upload checks that run before deep parsing."""

from __future__ import annotations

import io
import zipfile

from app.core.config import Settings
from app.rag.ingestion import errors

_ALLOWED = {
    "pdf": "application/pdf",
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "txt": "text/plain",
}
_BINARY_SIGNATURES = (
    b"%PDF-",
    b"PK\x03\x04",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"\x7fELF",
    b"\xd0\xcf\x11\xe0",
)


def validate_upload_bytes(
    *,
    content: bytes,
    filename: str,
    mime_type: str,
    settings: Settings,
) -> str:
    """Return the canonical extension or raise a typed ``ProcessingError``."""
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise errors.malformed_document("The file exceeds the upload limit.")
    if not content:
        raise errors.document_no_text()

    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in _ALLOWED or _ALLOWED[extension] != mime_type:
        raise errors.malformed_document("The declared file type does not match the name.")

    if extension == "pdf":
        if b"%PDF-" not in content[:1024]:
            raise errors.malformed_document("The PDF header is missing.")
    elif extension == "docx":
        if not content.startswith(b"PK\x03\x04"):
            raise errors.malformed_document("The DOCX container is not a ZIP archive.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                names = archive.namelist()
                required = {"[Content_Types].xml", "word/document.xml"}
                if not required.issubset(names):
                    raise errors.malformed_document("The DOCX container is incomplete.")
                if len(names) > 10_000:
                    raise errors.malformed_document("The DOCX has too many entries.")
                if any(".." in name or name.startswith("/") for name in names):
                    raise errors.malformed_document("The DOCX contains an unsafe entry path.")
                if any(name.endswith("vbaProject.bin") for name in names):
                    raise errors.macro_enabled_document()
                uncompressed = sum(info.file_size for info in archive.infolist())
                compressed = sum(info.compress_size for info in archive.infolist())
                if uncompressed > 100 * 1024 * 1024:
                    raise errors.docx_uncompressed_too_large()
                if compressed and uncompressed / compressed > 100:
                    raise errors.docx_compression_ratio_exceeded()
        except (zipfile.BadZipFile, OSError) as exc:
            raise errors.malformed_document("The DOCX container is corrupt.") from exc
    else:
        head = content[:8192]
        if b"\x00" in head or any(head.startswith(signature) for signature in _BINARY_SIGNATURES):
            raise errors.malformed_document("The TXT file contains binary data.")
    return extension
