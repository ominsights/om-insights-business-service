"""Legal vertical ports.

Ports describe what Legal business workflows need from collaborators. They are
owned by Legal services, not by infrastructure adapters, so a future extracted
Legal runtime can replace in-process adapters without rewriting workflows.
"""

from services.verticals.legal.ports.core import (
    LegalDocumentLibraryPort,
    LegalDocumentMetadataPort,
    LegalDocumentProcessingPort,
    LegalProjectMetadataPort,
    LegalProjectWorkspacePort,
    LegalResourceCounterPort,
)

__all__ = [
    "LegalDocumentLibraryPort",
    "LegalDocumentMetadataPort",
    "LegalDocumentProcessingPort",
    "LegalProjectMetadataPort",
    "LegalProjectWorkspacePort",
    "LegalResourceCounterPort",
]
