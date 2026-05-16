"""Outbound document ports used outside the Documents bounded area."""

from __future__ import annotations

from typing import Any, Protocol


class DocumentLibraryPort(Protocol):
    """Document library operations needed by vertical workflows."""

    def upload_document(
        self,
        business_id: str,
        filename: str,
        content: bytes,
        mime_type: str,
        project_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store a document and return metadata containing `document_id`."""

    def list_project_documents(
        self, business_id: str, project_id: str
    ) -> list[dict[str, Any]]:
        """Return documents linked to one project."""


class DocumentCleanupPort(Protocol):
    """Document cleanup operation used by project-level cascades."""

    def delete_document(self, document_id: str, business_id: str) -> bool:
        """Delete one owned document and its retrievable artifacts."""


class DocumentProcessingPort(Protocol):
    """Document-processing trigger used after a document is stored."""

    def trigger_document_processing(self, document_meta: dict[str, Any]) -> None:
        """Trigger File Processing for an uploaded document."""
