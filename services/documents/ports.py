"""Ports owned by the documents bounded context."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class DocumentLibraryPort(Protocol):
    """Document library operations exposed to other service packages."""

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


@dataclass(frozen=True)
class DocumentProcessingMessage:
    """Canonical Business Service to File Processing handoff payload."""

    document_id: str
    user_id: str
    business_id: str
    filename: str
    mime_type: str
    storage_key: str
    file_size: int
    action: str = "parse"
    vertical: str = "all"
    s3_bucket: str | None = None
    metadata: dict[str, Any] | None = None
    processing_mode: str = "default"

    @classmethod
    def from_meta(
        cls, document_meta: dict[str, Any], *, default_bucket: str
    ) -> "DocumentProcessingMessage":
        """Build a typed message from legacy dict metadata."""
        return cls(
            document_id=str(document_meta["document_id"]),
            user_id=str(document_meta["user_id"]),
            business_id=str(document_meta["business_id"]),
            filename=str(document_meta["filename"]),
            mime_type=str(document_meta["mime_type"]),
            storage_key=str(document_meta["storage_key"]),
            file_size=int(document_meta["file_size"]),
            action=str(document_meta.get("action") or "parse"),
            vertical=str(document_meta.get("vertical") or "all"),
            s3_bucket=document_meta.get("s3_bucket") or default_bucket,
            metadata=document_meta.get("metadata"),
            processing_mode=str(document_meta.get("processing_mode") or "default"),
        )

    @property
    def idempotency_key(self) -> str:
        """Document/action identity lets same-name uploads process independently."""
        return f"{self.document_id}:{self.action}"

    def as_worker_payload(self) -> dict[str, Any]:
        """Payload consumed by File Processing workers."""
        return {
            "schema_version": "1.0.0",
            "action": self.action,
            "document_id": self.document_id,
            "user_id": self.user_id,
            "business_id": self.business_id,
            "filename": self.filename,
            "mime_type": self.mime_type,
            "s3_bucket": self.s3_bucket,
            "s3_key": self.storage_key,
            "file_size": self.file_size,
            "vertical": self.vertical,
            "metadata": self.metadata,
            "processing_mode": self.processing_mode,
            "idempotency_key": self.idempotency_key,
        }


class FileProcessingHandoffPort(Protocol):
    """Transport capability for sending one File Processing handoff."""

    def trigger_processing(self, message: DocumentProcessingMessage) -> None:
        """Start parsing for one document-processing message."""


class ProjectWorkspacePort(Protocol):
    """Project/workspace operations exposed to other service packages."""

    def create_project(
        self,
        business_id: str,
        name: str,
        description: str = "",
        tags: list[str] | None = None,
        is_default: bool = False,
    ) -> dict[str, Any]:
        """Create a project and return its metadata."""

    def delete_project(self, project_id: str, business_id: str) -> bool:
        """Delete a project and cascade its documents through the document port."""


class QueryDocumentScopePort(Protocol):
    """Document repository operations exposed for query scoping."""

    def search_by_filename(
        self, business_id: str, filename: str, *, limit: int = 5
    ) -> list[dict[str, Any]]:
        """Search owned documents by filename."""

    def find_by_id(self, document_id: str, business_id: str) -> dict[str, Any] | None:
        """Return one owned document."""

    def find_by_ids(
        self, business_id: str, document_ids: list[str]
    ) -> list[dict[str, Any]]:
        """Return owned documents for a trusted explicit scope."""

    def find_by_project(self, project_id: str, business_id: str) -> list[dict[str, Any]]:
        """Return documents linked to one project."""


class QueryProjectScopePort(Protocol):
    """Project repository operations exposed for query scoping."""

    def find_by_id(self, project_id: str, business_id: str) -> dict[str, Any] | None:
        """Return one owned project."""
