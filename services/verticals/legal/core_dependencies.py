"""Core-platform dependency bundle consumed by the Legal vertical."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from services.verticals.legal.ports.core import (
    LegalDocumentLibraryPort,
    LegalDocumentMetadataPort,
    LegalDocumentProcessingPort,
    LegalProjectMetadataPort,
    LegalProjectWorkspacePort,
    LegalResourceCounterPort,
    LegalStructuredExtractionPort,
)


@dataclass(frozen=True, slots=True)
class LegalCoreDependencies:
    """Explicit core capabilities Legal needs from the platform runtime."""

    mongodb: MongoDBAdapter
    document_repo: LegalDocumentMetadataPort
    project_repo: LegalProjectMetadataPort
    document_service: LegalDocumentLibraryPort
    project_service: LegalProjectWorkspacePort
    document_processing_trigger_service: LegalDocumentProcessingPort
    resource_counter_service: LegalResourceCounterPort
    context_engine: LegalStructuredExtractionPort

    @classmethod
    def from_core_container(cls, core_container: Any) -> "LegalCoreDependencies":
        """Build Legal's narrow core bundle from today's root composition root."""

        documents = core_container.documents
        return cls(
            mongodb=core_container.mongodb,
            document_repo=documents.document_repo,
            project_repo=documents.project_repo,
            document_service=documents.document_service,
            project_service=documents.project_service,
            document_processing_trigger_service=documents.document_processing_trigger_service,
            resource_counter_service=core_container.billing_entitlements.resource_counter_service,
            context_engine=core_container.context_engine_adapter,
        )


__all__ = ["LegalCoreDependencies"]
