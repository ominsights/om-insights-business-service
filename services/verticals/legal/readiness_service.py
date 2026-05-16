"""Route-facing Legal readiness packet service facade.

Deterministic packet assembly is split into internal workflow slices so packet
assembly, context building, AI merge, sections, warnings, and source references
stay reviewable as the Legal vertical grows.
"""

from __future__ import annotations

from repositories.document_repository import DocumentRepository
from repositories.verticals.legal.readiness_repository import LegalReadinessPacketRepository
from repositories.verticals.legal.repositories import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtImportRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from services.verticals.legal.readiness.ai_merge import LegalReadinessAiMergeMixin
from services.verticals.legal.readiness.assembly import LegalReadinessAssemblyMixin
from services.verticals.legal.readiness.context import LegalReadinessContextMixin
from services.verticals.legal.readiness.document_sections import (
    LegalReadinessDocumentSectionsMixin,
)
from services.verticals.legal.readiness.sections import LegalReadinessSectionsMixin
from services.verticals.legal.readiness.source_refs import LegalReadinessSourceRefsMixin
from services.verticals.legal.readiness.sources import LegalReadinessSourcesMixin
from services.verticals.legal.readiness.warnings import LegalReadinessWarningsMixin


class LegalReadinessService(
    LegalReadinessAssemblyMixin,
    LegalReadinessSourcesMixin,
    LegalReadinessContextMixin,
    LegalReadinessAiMergeMixin,
    LegalReadinessSectionsMixin,
    LegalReadinessDocumentSectionsMixin,
    LegalReadinessWarningsMixin,
    LegalReadinessSourceRefsMixin,
):
    """Builds source-checkable pre-hearing readiness packets."""

    def __init__(
        self,
        matter_repository: LegalMatterRepository,
        import_repository: LegalCourtImportRepository,
        timeline_repository: LegalTimelineRepository,
        action_repository: LegalActionLedgerRepository,
        change_signal_repository: LegalChangeSignalRepository,
        readiness_repository: LegalReadinessPacketRepository,
        document_repository: DocumentRepository,
    ):
        self.matter_repository = matter_repository
        self.import_repository = import_repository
        self.timeline_repository = timeline_repository
        self.action_repository = action_repository
        self.change_signal_repository = change_signal_repository
        self.readiness_repository = readiness_repository
        self.document_repository = document_repository
