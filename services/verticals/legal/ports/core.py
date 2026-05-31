"""Core-platform ports consumed by the Legal vertical.

Legal should describe what it needs from core services without binding product
logic to core repository classes. Today these aliases point at owner-local core
ports; after extraction they become HTTP/event clients with the same contracts.
"""

from __future__ import annotations

from typing import TypeAlias

from services.billing_entitlements.ports import ResourceCounterPort
from services.context_engine.ports import StructuredExtractionPort
from services.documents.ports import (
    DocumentLibraryPort,
    DocumentProcessingPort,
    ProjectWorkspacePort,
    QueryDocumentScopePort,
    QueryProjectScopePort,
)

LegalDocumentLibraryPort: TypeAlias = DocumentLibraryPort
LegalDocumentProcessingPort: TypeAlias = DocumentProcessingPort
LegalDocumentMetadataPort: TypeAlias = QueryDocumentScopePort
LegalProjectMetadataPort: TypeAlias = QueryProjectScopePort
LegalProjectWorkspacePort: TypeAlias = ProjectWorkspacePort
LegalResourceCounterPort: TypeAlias = ResourceCounterPort
LegalStructuredExtractionPort: TypeAlias = StructuredExtractionPort

__all__ = [
    "LegalDocumentLibraryPort",
    "LegalDocumentMetadataPort",
    "LegalDocumentProcessingPort",
    "LegalProjectMetadataPort",
    "LegalProjectWorkspacePort",
    "LegalResourceCounterPort",
    "LegalStructuredExtractionPort",
]
