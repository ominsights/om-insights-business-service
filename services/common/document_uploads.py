"""Document upload validation and idempotency helpers."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


class DocumentUploadError(ValueError):
    """Raised when upload bytes violate the document service contract."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)

    def to_error(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


@dataclass(frozen=True)
class DocumentContentIdentity:
    """Stable identity for retry protection and observability."""

    sha256: str
    size_bytes: int


def validate_document_bytes(content: bytes, *, max_file_size_mb: int) -> None:
    """Enforce the service-owned upload size invariant."""
    max_bytes = max(int(max_file_size_mb or 0), 1) * 1024 * 1024
    if len(content) > max_bytes:
        raise DocumentUploadError(
            "FILE_TOO_LARGE",
            f"File size exceeds {max_file_size_mb}MB limit",
        )


def document_content_identity(content: bytes) -> DocumentContentIdentity:
    """Return a content hash without deciding whether duplicates are allowed."""
    return DocumentContentIdentity(
        sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content),
    )

