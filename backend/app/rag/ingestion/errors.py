"""Typed document-processing failures.

``code`` values are the stable `errorCode` vocabulary from
``document-processing-contract.md`` and are stored on a failed document.
"""

from __future__ import annotations


class ProcessingError(Exception):
    """A document failed during ingestion with a user-safe typed code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def encrypted_document() -> ProcessingError:
    return ProcessingError("encrypted_document", "The PDF is encrypted.")


def malformed_document(detail: str = "The file could not be read.") -> ProcessingError:
    return ProcessingError("malformed_document", detail)


def macro_enabled_document() -> ProcessingError:
    return ProcessingError("macro_enabled_document", "Macro-enabled documents are not supported.")


def scanned_document() -> ProcessingError:
    return ProcessingError("scanned_document", "The PDF has no usable text layer.")


def document_no_text() -> ProcessingError:
    return ProcessingError("document_no_text", "No extractable text was found.")


def too_many_pages(limit: int) -> ProcessingError:
    return ProcessingError("document_too_many_pages", f"The PDF exceeds the {limit}-page limit.")


def extracted_text_too_large(limit: int) -> ProcessingError:
    return ProcessingError(
        "document_extracted_text_too_large", "The extracted text exceeds the limit."
    )


def unsupported_encoding() -> ProcessingError:
    return ProcessingError(
        "document_text_encoding_unsupported", "The text encoding is not supported."
    )


def docx_uncompressed_too_large() -> ProcessingError:
    return ProcessingError(
        "document_docx_uncompressed_too_large", "The DOCX expands beyond the size limit."
    )


def docx_compression_ratio_exceeded() -> ProcessingError:
    return ProcessingError(
        "document_docx_compression_ratio_exceeded", "The DOCX compression ratio is too high."
    )


def too_many_chunks(limit: int) -> ProcessingError:
    return ProcessingError("document_too_many_chunks", "The document has too many chunks.")


def chunk_exceeds_hard_cap() -> ProcessingError:
    return ProcessingError("chunk_exceeds_hard_cap", "A chunk exceeds the hard token cap.")
