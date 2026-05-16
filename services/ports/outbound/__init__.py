"""Outbound service ports.

Outbound ports describe collaborators a service needs from another bounded
area. They let Legal depend on stable core capabilities such as documents,
projects, resource counters, and Context Engine extraction without importing
the concrete core service classes.
"""

from services.ports.outbound.ai import ContextEngineQueryPort, StructuredExtractionPort
from services.ports.outbound.business_mode import ResourceCounterPort
from services.ports.outbound.documents import (
    DocumentCleanupPort,
    DocumentLibraryPort,
    DocumentProcessingPort,
)
from services.ports.outbound.projects import ProjectWorkspacePort
from services.ports.outbound.query import (
    BusinessLookupPort,
    EntitlementDecisionPort,
    QueryDocumentScopePort,
    QueryProjectScopePort,
    QueryRateLimitPort,
    QueryTurnRecorderPort,
    QueryUsageRecorderPort,
)

__all__ = [
    "DocumentCleanupPort",
    "DocumentLibraryPort",
    "DocumentProcessingPort",
    "ProjectWorkspacePort",
    "BusinessLookupPort",
    "ContextEngineQueryPort",
    "EntitlementDecisionPort",
    "QueryDocumentScopePort",
    "QueryProjectScopePort",
    "QueryRateLimitPort",
    "QueryTurnRecorderPort",
    "QueryUsageRecorderPort",
    "ResourceCounterPort",
    "StructuredExtractionPort",
]
