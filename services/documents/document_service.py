"""Document service.

This service owns the business story for document metadata: upload validation,
idempotency, parsed-content lookup, cache invalidation, and fail-closed delete
sequencing. Raw storage mechanics live behind DocumentStorageAdapter so this
service does not need to know S3 clients, filesystem paths, or object-version
pagination.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from shared_layer.logging import StructuredLogger

from config.settings import Settings
from services.billing_entitlements.ports import ResourceCounterPort
from services.common.document_uploads import (
    document_content_identity,
    validate_document_bytes,
)
from services.common.observability import safe_filename_fields, safe_storage_key_fields
from services.documents.ports import DocumentCleanupPort, DocumentLibraryPort

logger = StructuredLogger.get_logger("business-service")


class DocumentDeletionCleanupError(RuntimeError):
    """Raised when a delete cannot prove retrievable artifacts are gone."""


class DocumentService(DocumentLibraryPort, DocumentCleanupPort):
    """Business-owned document management use cases."""

    def __init__(
        self,
        document_repo,
        settings: Settings,
        storage_adapter,
        context_engine_adapter=None,
        resource_counter_service: ResourceCounterPort | None = None,
    ):
        self._repo = document_repo
        self._settings = settings
        self._storage = storage_adapter
        self._context_engine_adapter = context_engine_adapter
        self._resource_counter_service = resource_counter_service

    def upload_document(
        self,
        business_id: str,
        filename: str,
        content: bytes,
        mime_type: str,
        project_id: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Upload raw bytes, create metadata, and return worker-ready keys."""
        validate_document_bytes(content, max_file_size_mb=self._settings.max_file_size_mb)
        content_identity = document_content_identity(content)

        replay = self._find_recent_duplicate_upload(
            business_id=business_id,
            filename=filename,
            content_sha256=content_identity.sha256,
            project_id=project_id,
        )
        if replay:
            logger.info(
                "Document upload replayed from recent duplicate",
                component="DocumentService",
                operation="upload_document",
                business_id=business_id,
                document_id=replay.get("document_id"),
                **safe_filename_fields(filename),
            )
            return self._upload_response(replay, idempotent_replay=True)

        document_id = f"doc_{uuid.uuid4().hex[:12]}"
        file_ext = filename.split(".")[-1] if "." in filename else "bin"
        storage_key = f"documents/{business_id}/{document_id}.{file_ext}"
        url = self._storage.upload_raw(storage_key, content, mime_type)

        now = datetime.now(timezone.utc)
        document = {
            "_id": document_id,
            "document_id": document_id,
            "business_id": business_id,
            "filename": filename,
            "storage_key": storage_key,
            "mime_type": mime_type,
            "size_bytes": len(content),
            "url": url,
            "content_sha256": content_identity.sha256,
            "status": "uploaded",
            "created_at": now,
            "updated_at": now,
        }
        if metadata:
            document["metadata"] = dict(metadata)
        if project_id:
            document["project_id"] = project_id

        self._repo.insert(document)
        if project_id:
            self._repo.update_project_timestamp(project_id, business_id)
        self._record_resource_delta(
            business_id=business_id,
            resource="linked_documents",
            delta=1,
            source="document_upload",
            idempotency_key=f"document_upload:{document_id}:count",
            metadata={"document_id": document_id},
        )
        self._record_resource_delta(
            business_id=business_id,
            resource="storage_bytes",
            delta=len(content),
            source="document_upload",
            idempotency_key=f"document_upload:{document_id}:bytes",
            metadata={"document_id": document_id},
        )

        logger.info(
            "Document uploaded",
            component="DocumentService",
            operation="upload_document",
            business_id=business_id,
            document_id=document_id,
            size_bytes=len(content),
            **safe_filename_fields(filename),
            **safe_storage_key_fields(storage_key),
        )
        self._invalidate_context_cache(business_id)
        return self._upload_response(document)

    def list_project_documents(self, business_id: str, project_id: str) -> list[dict[str, Any]]:
        """List documents attached to a project for service-level orchestration."""
        return self._repo.find_by_project(project_id, business_id)

    def list_documents(self, business_id: str, page: int = 1, page_size: int = 20) -> dict[str, Any]:
        """List documents for a business."""
        docs, total = self._repo.find_by_business(business_id, page=page, page_size=page_size)
        documents = [
            {
                "document_id": doc.get("document_id"),
                "filename": doc.get("filename"),
                "mime_type": doc.get("mime_type"),
                "size_bytes": doc.get("size_bytes"),
                "url": doc.get("url"),
                "status": doc.get("status"),
                "processing_error": doc.get("processing_error"),
                "created_at": doc.get("created_at"),
            }
            for doc in docs
        ]
        return {"documents": documents, "total": total, "page": page, "page_size": page_size}

    def get_document(self, document_id: str, business_id: str) -> Optional[dict[str, Any]]:
        """Get document metadata by ID with business ownership check."""
        doc = self._repo.find_by_id(document_id, business_id)
        if not doc:
            return None
        return {
            "document_id": doc.get("document_id"),
            "filename": doc.get("filename"),
            "mime_type": doc.get("mime_type"),
            "size_bytes": doc.get("size_bytes"),
            "url": doc.get("url"),
            "status": doc.get("status"),
            "created_at": doc.get("created_at"),
            "updated_at": doc.get("updated_at"),
            "processed_at": doc.get("processed_at"),
            "chunks_count": doc.get("chunks_count"),
            "processing_error": doc.get("processing_error"),
        }

    def mark_processing_started(self, document_id: str, business_id: str) -> bool:
        """Record that parsing handoff has started for one owned document."""
        marked = bool(self._repo.mark_processing_started(document_id, business_id))
        if marked:
            logger.info(
                "Document processing marked started",
                component="DocumentService",
                operation="mark_processing_started",
                business_id=business_id,
                document_id=document_id,
            )
            self._invalidate_context_cache(business_id)
        return marked

    def get_parsed_content(self, document_id: str, business_id: str) -> Optional[str]:
        """Return parsed markdown content or chunk fallback for one owned document."""
        doc = self._repo.find_by_id(document_id, business_id)
        if not doc:
            return None

        storage_key = f"processed/{business_id}/{document_id}/extracted.md"
        try:
            content = self._storage.read_text(storage_key)
            if content is not None:
                return content
            return self._parsed_content_from_chunks(document_id, business_id)
        except Exception as exc:
            logger.warning(
                "Parsed content not found or error reading",
                component="DocumentService",
                operation="get_parsed_content",
                business_id=business_id,
                document_id=document_id,
                error=str(exc),
                error_type=exc.__class__.__name__,
                **safe_storage_key_fields(storage_key),
            )
            return self._parsed_content_from_chunks(document_id, business_id)

    def delete_document(self, document_id: str, business_id: str) -> bool:
        """Delete document metadata and fail closed if artifacts may remain searchable."""
        doc = self._repo.find_by_id(document_id, business_id)
        if not doc:
            return False

        storage_key = doc.get("storage_key")
        if storage_key:
            try:
                self._storage.delete_raw(storage_key)
            except Exception as exc:
                logger.error(
                    "Raw document storage cleanup failed",
                    component="DocumentService",
                    operation="delete_document",
                    business_id=business_id,
                    document_id=document_id,
                    error=str(exc),
                    error_type=exc.__class__.__name__,
                    **safe_storage_key_fields(storage_key),
                )
                raise DocumentDeletionCleanupError(
                    f"Raw storage object could not be deleted for key {storage_key}; "
                    "document metadata was preserved for retry"
                ) from exc
        try:
            self._storage.delete_processed_artifacts(business_id, document_id)
        except Exception as exc:
            logger.error(
                "Processed document artifact cleanup failed",
                component="DocumentService",
                operation="delete_document",
                business_id=business_id,
                document_id=document_id,
                error=str(exc),
            )
            raise DocumentDeletionCleanupError(
                f"Processed artifacts could not be deleted for document {document_id}; "
                "document metadata was preserved for retry"
            ) from exc

        try:
            deleted_chunks = self._repo.delete_chunks(document_id, business_id)
            logger.info(
                "Document chunks deleted",
                component="DocumentService",
                operation="delete_document",
                business_id=business_id,
                document_id=document_id,
                deleted_chunks=deleted_chunks,
            )
        except Exception as exc:
            logger.error(
                "Document chunk cleanup failed",
                component="DocumentService",
                operation="delete_document",
                business_id=business_id,
                document_id=document_id,
                error=str(exc),
            )
            raise DocumentDeletionCleanupError(
                f"Document chunks could not be deleted for {document_id}; document metadata was preserved for retry"
            ) from exc

        self._repo.delete(document_id, business_id)
        size_bytes = int(doc.get("size_bytes") or 0)
        self._record_resource_delta(
            business_id=business_id,
            resource="linked_documents",
            delta=-1,
            source="document_delete",
            idempotency_key=f"document_delete:{document_id}:count",
            metadata={"document_id": document_id},
        )
        if size_bytes:
            self._record_resource_delta(
                business_id=business_id,
                resource="storage_bytes",
                delta=-size_bytes,
                source="document_delete",
                idempotency_key=f"document_delete:{document_id}:bytes",
                metadata={"document_id": document_id},
            )
        project_id = doc.get("project_id")
        if project_id:
            try:
                self._repo.update_project_timestamp(project_id, business_id)
            except Exception as exc:
                logger.warning(
                    "Project timestamp update after document delete failed",
                    component="DocumentService",
                    operation="delete_document",
                    business_id=business_id,
                    project_id=project_id,
                    error=str(exc),
                    error_type=exc.__class__.__name__,
                )

        logger.info(
            "Document deleted",
            component="DocumentService",
            operation="delete_document",
            business_id=business_id,
            document_id=document_id,
        )
        self._invalidate_context_cache(business_id)
        return True

    def search_documents(self, business_id: str, query: str, limit: int = 10) -> dict[str, Any]:
        """Search documents by filename for a business."""
        docs = self._repo.search_by_filename(business_id, query, limit)
        documents = []
        for doc in docs:
            project_name = None
            if doc.get("project_id"):
                project = self._repo.find_project_name(doc["project_id"], business_id)
                if project:
                    project_name = project.get("name")
            documents.append(
                {
                    "document_id": doc.get("document_id", str(doc.get("_id", ""))),
                    "filename": doc.get("filename", ""),
                    "project_name": project_name,
                    "uploaded_at": str(doc.get("created_at", "")),
                    "file_size": doc.get("size_bytes", doc.get("file_size", 0)),
                    "status": doc.get("status", "unknown"),
                }
            )
        return {"documents": documents, "total": len(documents), "query": query}

    def get_storage_usage(self, business_id: str) -> dict[str, Any]:
        """Get storage usage for a business."""
        return self._repo.get_storage_usage(business_id)

    def _find_recent_duplicate_upload(
        self,
        *,
        business_id: str,
        filename: str,
        content_sha256: str,
        project_id: Optional[str],
    ) -> Optional[dict[str, Any]]:
        """Return a recent duplicate when repository support is available."""
        finder = getattr(self._repo, "find_recent_duplicate_upload", None)
        if not callable(finder):
            return None
        window_minutes = max(
            int(
                getattr(
                    self._settings,
                    "document_upload_idempotency_window_minutes",
                    10,
                )
                or 10
            ),
            1,
        )
        return finder(
            business_id=business_id,
            filename=filename,
            content_sha256=content_sha256,
            project_id=project_id,
            created_after=datetime.now(timezone.utc) - timedelta(minutes=window_minutes),
        )

    def _record_resource_delta(
        self,
        *,
        business_id: str,
        resource: str,
        delta: int,
        source: str,
        idempotency_key: str,
        metadata: dict[str, Any],
    ) -> None:
        if not self._resource_counter_service:
            return
        self._resource_counter_service.record_delta(
            business_id=business_id,
            resource=resource,
            delta=delta,
            source=source,
            idempotency_key=idempotency_key,
            metadata=metadata,
        )

    @staticmethod
    def _upload_response(document: dict[str, Any], *, idempotent_replay: bool = False) -> dict[str, Any]:
        """Return the stable upload response used by routes and workers."""
        return {
            "document_id": document["document_id"],
            "filename": document["filename"],
            "url": document.get("url"),
            "size_bytes": document.get("size_bytes", 0),
            "storage_key": document.get("storage_key"),
            "content_sha256": document.get("content_sha256"),
            "status": document.get("status"),
            "idempotent_replay": idempotent_replay,
        }

    def _parsed_content_from_chunks(self, document_id: str, business_id: str) -> Optional[str]:
        """Fallback for older processed documents that have chunks but no extracted.md."""
        chunk_reader = getattr(self._repo, "find_chunks_by_document", None)
        if not callable(chunk_reader):
            return None
        chunks = chunk_reader(document_id, business_id)
        parts = []
        for chunk in chunks:
            metadata = chunk.get("metadata") if isinstance(chunk.get("metadata"), dict) else {}
            content = chunk.get("content") or metadata.get("content")
            if isinstance(content, str) and content.strip():
                parts.append(content.strip())
        if not parts:
            return None
        return "\n\n".join(parts)

    def _invalidate_context_cache(self, business_id: str) -> None:
        """Best-effort CE cache invalidation after document mutations."""
        if not self._context_engine_adapter:
            logger.warning(
                "Skipping cache invalidation; ContextEngineAdapter missing.",
                component="DocumentService",
                operation="invalidate_context_cache",
                business_id=business_id,
            )
            return
        self._context_engine_adapter.invalidate_cache(business_id, source="DocumentService")
