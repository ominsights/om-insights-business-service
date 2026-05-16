"""Typed dependency bundle for the Legal matter service facade.

The Legal matter facade coordinates many product workflows: CRUD, imports,
timeline, obligations, readiness, AI extraction, sync, and order PDF handoff.
Keeping those collaborators in one typed bundle makes container wiring readable
without creating a second vertical container or forcing every mixin to own
constructor parameters directly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from adapters.verticals.legal.contracts import LegalCourtDataProvider
from repositories.documents import DocumentRepository, ProjectRepository
from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtImportRepository,
    LegalMatterRepository,
    LegalReadinessPacketRepository,
    LegalTimelineRepository,
)
from services.ports.outbound.ai import StructuredExtractionPort
from services.ports.outbound.business_mode import ResourceCounterPort
from services.ports.outbound.documents import DocumentLibraryPort
from services.ports.outbound.projects import ProjectWorkspacePort
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.matters.ai_extraction.validator import LegalAIExtractionValidator
from services.verticals.legal.order_pdf_service import LegalOrderPdfDownloadService
from services.verticals.legal.readiness_service import LegalReadinessService
from services.verticals.legal.sync_service import LegalMatterSyncService


@dataclass(frozen=True)
class LegalMatterRepositories:
    """Repositories owned or consumed by Legal matter workflows."""

    matter: LegalMatterRepository
    imports: LegalCourtImportRepository
    timeline: LegalTimelineRepository
    actions: LegalActionLedgerRepository
    change_signals: LegalChangeSignalRepository
    readiness: LegalReadinessPacketRepository
    documents: DocumentRepository
    projects: ProjectRepository
    extraction_runs: Any | None = None


@dataclass(frozen=True)
class LegalMatterCollaborators:
    """Focused services/adapters that the Legal matter facade orchestrates."""

    readiness: LegalReadinessService | None = None
    sync: LegalMatterSyncService | None = None
    resource_counter: ResourceCounterPort | None = None
    projects: ProjectWorkspacePort | None = None
    documents: DocumentLibraryPort | None = None
    order_pdfs: LegalOrderPdfDownloadService | None = None
    context_engine: StructuredExtractionPort | None = None
    extraction_validator: LegalAIExtractionValidator | None = None


@dataclass(frozen=True)
class LegalMatterDependencies:
    """Single constructor input for the Legal matter route-facing facade."""

    repositories: LegalMatterRepositories
    settings: LegalVerticalSettings
    court_data_provider: LegalCourtDataProvider | None = None
    collaborators: LegalMatterCollaborators = field(default_factory=LegalMatterCollaborators)
