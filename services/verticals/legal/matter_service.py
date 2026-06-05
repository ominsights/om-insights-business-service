"""Route-facing Legal matter service facade.

The facade keeps the public service contract stable while workflow methods live
in focused internal modules under `services.verticals.legal.matters`.
"""

from __future__ import annotations

from services.verticals.legal.matters.ai_extraction.candidates import (
    LegalMatterExtractionCandidatesMixin,
)
from services.verticals.legal.matters.ai_extraction.run_state import LegalMatterExtractionRunStateMixin
from services.verticals.legal.matters.ai_extraction.validator import LegalAIExtractionValidator
from services.verticals.legal.matters.court_records.change_signals import LegalMatterChangeSignalsMixin
from services.verticals.legal.matters.court_records.import_confirm import LegalMatterImportConfirmMixin
from services.verticals.legal.matters.court_records.import_refresh import LegalMatterImportRefreshMixin
from services.verticals.legal.matters.lifecycle.dashboard import LegalMatterDashboardMixin
from services.verticals.legal.matters.lifecycle.lifecycle import LegalMatterLifecycleMixin
from services.verticals.legal.matters.lifecycle.scope import LegalMatterScopeMixin
from services.verticals.legal.matters.lifecycle.source_recording import LegalMatterSourceRecordingMixin
from services.verticals.legal.matters.obligation_review.queue_dispatch import LegalMatterObligationReviewQueueMixin
from services.verticals.legal.matters.obligation_review.workflow import LegalMatterObligationReviewWorkflowMixin
from services.verticals.legal.matters.readiness_context.readiness import LegalMatterReadinessMixin
from services.verticals.legal.matters.summary.matter_ai_summary import LegalMatterAISummaryMixin
from services.verticals.legal.matters.support.facade_dependencies import LegalMatterDependencies
from services.verticals.legal.matters.timeline.obligations import LegalMatterObligationsMixin
from services.verticals.legal.matters.timeline.timeline import LegalMatterTimelineMixin
from services.verticals.legal.readiness_service import LegalReadinessService
from services.verticals.legal.sync_service import LegalMatterSyncService


class LegalMatterService(
    LegalMatterSourceRecordingMixin,
    LegalMatterLifecycleMixin,
    LegalMatterImportRefreshMixin,
    LegalMatterImportConfirmMixin,
    LegalMatterTimelineMixin,
    LegalMatterObligationsMixin,
    LegalMatterExtractionCandidatesMixin,
    LegalMatterExtractionRunStateMixin,
    LegalMatterObligationReviewQueueMixin,
    LegalMatterObligationReviewWorkflowMixin,
    LegalMatterReadinessMixin,
    LegalMatterScopeMixin,
    LegalMatterAISummaryMixin,
    LegalMatterDashboardMixin,
    LegalMatterChangeSignalsMixin,
):
    """Coordinates Legal matter workflows through focused internal slices."""

    def __init__(self, dependencies: LegalMatterDependencies):
        """Initialize from one typed dependency bundle built by the Legal container."""
        self.dependencies = dependencies
        repositories = dependencies.repositories
        collaborators = dependencies.collaborators

        # Keep focused workflow mixins on explicit repository attributes while
        # grouping constructor wiring through one dependency bundle.
        self.repository = repositories.matter
        self.snapshot_repository = repositories.snapshots
        self.timeline_repository = repositories.timeline
        self.action_repository = repositories.actions
        self.change_signal_repository = repositories.change_signals
        self.readiness_repository = repositories.readiness
        self.document_repository = repositories.documents
        self.project_repository = repositories.projects
        self.settings = dependencies.settings
        self.court_data_provider = dependencies.court_data_provider
        self.resource_counter_service = collaborators.resource_counter
        self.extraction_run_repository = repositories.extraction_runs
        self.matter_ai_summary_repository = repositories.matter_ai_summaries
        self.matter_source_ledger_repository = repositories.matter_source_ledger
        self.legal_intelligence_repository = repositories.intelligence
        self.legal_intelligence_judge_job_repository = repositories.intelligence_judge_jobs
        self.project_service = collaborators.projects
        self.document_service = collaborators.documents
        self.order_pdf_service = collaborators.order_pdfs
        self.context_engine_adapter = collaborators.context_engine
        self.matter_ai_summary_transport = collaborators.matter_ai_summary_transport
        self.obligation_review_transport = collaborators.obligation_review_transport
        self.legal_intelligence = collaborators.legal_intelligence
        self.extraction_validator = collaborators.extraction_validator or LegalAIExtractionValidator()
        self.readiness_service = collaborators.readiness or LegalReadinessService(
            repositories.matter,
            repositories.snapshots,
            repositories.timeline,
            repositories.actions,
            repositories.change_signals,
            repositories.readiness,
            repositories.documents,
        )
        self.sync_service = collaborators.sync or LegalMatterSyncService(
            repositories.matter,
            repositories.snapshots,
            repositories.timeline,
            repositories.actions,
            repositories.change_signals,
            dependencies.court_data_provider,
            repositories.matter_source_ledger,
        )
