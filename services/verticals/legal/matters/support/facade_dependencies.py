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
from repositories.document_repository import DocumentRepository
from repositories.project_repository import ProjectRepository
from repositories.verticals.legal.readiness_repository import (
    LegalReadinessPacketRepository,
)
from repositories.verticals.legal.repositories import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtImportRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.matters.ai_extraction.validator import LegalAIExtractionValidator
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
    resource_counter: Any | None = None
    projects: Any | None = None
    documents: Any | None = None
    order_pdfs: Any | None = None
    context_engine: Any | None = None
    extraction_validator: LegalAIExtractionValidator | None = None


@dataclass(frozen=True)
class LegalMatterDependencies:
    """Single constructor input for the Legal matter route-facing facade."""

    repositories: LegalMatterRepositories
    settings: LegalVerticalSettings
    court_data_provider: LegalCourtDataProvider | None = None
    collaborators: LegalMatterCollaborators = field(
        default_factory=LegalMatterCollaborators
    )
