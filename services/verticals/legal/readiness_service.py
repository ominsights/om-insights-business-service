"""Route-facing Legal readiness packet service facade.

Deterministic packet assembly is split into internal workflow slices so packet
assembly, context building, AI merge, sections, warnings, and source references
stay reviewable as the Legal vertical grows.
"""

from __future__ import annotations

from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtSnapshotRepository,
    LegalMatterRepository,
    LegalReadinessPacketRepository,
    LegalTimelineRepository,
)
from services.verticals.legal.ports import LegalDocumentMetadataPort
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
        snapshot_repository: LegalCourtSnapshotRepository,
        timeline_repository: LegalTimelineRepository,
        action_repository: LegalActionLedgerRepository,
        change_signal_repository: LegalChangeSignalRepository,
        readiness_repository: LegalReadinessPacketRepository,
        document_repository: LegalDocumentMetadataPort,
    ):
        self.matter_repository = matter_repository
        self.snapshot_repository = snapshot_repository
        self.timeline_repository = timeline_repository
        self.action_repository = action_repository
        self.change_signal_repository = change_signal_repository
        self.readiness_repository = readiness_repository
        self.document_repository = document_repository
