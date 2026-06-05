"""Legal vertical dependency graph.

This container composes Legal repositories, services, and provider adapters
from core Business Service dependencies. FastAPI dependencies, Lambda workers,
and service registries import this factory instead of rebuilding Legal wiring.
"""

from functools import cached_property, lru_cache

from adapters.verticals.legal.ecourts_india import EcourtsIndiaCourtDataAdapter
from adapters.verticals.legal.matter_ai_summary_adapter import LegalMatterAISummaryTransportAdapter
from adapters.verticals.legal.obligation_review_adapter import LegalObligationReviewTransportAdapter
from adapters.verticals.legal.order_pdf_adapter import LegalOrderPdfTransportAdapter
from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalAIExtractionRunRepository,
    LegalChangeSignalRepository,
    LegalCourtSnapshotRepository,
    LegalIntelligenceJudgeJobRepository,
    LegalIntelligenceRepository,
    LegalMatterAISummaryRepository,
    LegalMatterRepository,
    LegalReadinessPacketRepository,
    LegalTimelineRepository,
    MatterSourceLedgerRepository,
)
from services.verticals.legal.config import LegalVerticalSettings, get_legal_settings
from services.verticals.legal.core_dependencies import LegalCoreDependencies
from services.verticals.legal.intelligence import LegalCourtIntelligenceService
from services.verticals.legal.intelligence.observations.writer import LegalIntelligenceObservationWriter
from services.verticals.legal.intelligence.rules.registry import LegalIntelligenceRuleRegistry
from services.verticals.legal.matter_service import LegalMatterService
from services.verticals.legal.matters.support.facade_dependencies import (
    LegalMatterCollaborators,
    LegalMatterDependencies,
    LegalMatterRepositories,
)
from services.verticals.legal.order_pdf_service import LegalOrderPdfDownloadService
from services.verticals.legal.ports.outbound import LegalCourtDataProvider
from services.verticals.legal.providers.ecourts_india import (
    EcourtsIndiaCourtDataProvider,
)
from services.verticals.legal.readiness_service import LegalReadinessService
from services.verticals.legal.sync_service import LegalMatterSyncService


class LegalVerticalContainer:
    """Small vertical-local container backed by owner-local core boundaries."""

    def __init__(
        self,
        core_dependencies: LegalCoreDependencies | None = None,
        settings: LegalVerticalSettings | None = None,
    ):
        if core_dependencies is None:
            from container import get_container

            core_dependencies = LegalCoreDependencies.from_core_container(get_container())
        self._core_deps = core_dependencies
        # Legal-owned provider config is intentionally separate from core
        # settings so future verticals do not add their secrets to platform init.
        self._settings = settings or get_legal_settings()

    @cached_property
    def repository(self) -> LegalMatterRepository:
        return LegalMatterRepository(self._core_deps.mongodb)

    @cached_property
    def snapshot_repository(self) -> LegalCourtSnapshotRepository:
        return LegalCourtSnapshotRepository(self._core_deps.mongodb)

    @cached_property
    def timeline_repository(self) -> LegalTimelineRepository:
        return LegalTimelineRepository(self._core_deps.mongodb)

    @cached_property
    def action_repository(self) -> LegalActionLedgerRepository:
        return LegalActionLedgerRepository(self._core_deps.mongodb)

    @cached_property
    def change_signal_repository(self) -> LegalChangeSignalRepository:
        return LegalChangeSignalRepository(self._core_deps.mongodb)

    @cached_property
    def readiness_repository(self) -> LegalReadinessPacketRepository:
        return LegalReadinessPacketRepository(self._core_deps.mongodb)

    @cached_property
    def extraction_run_repository(self) -> LegalAIExtractionRunRepository:
        return LegalAIExtractionRunRepository(self._core_deps.mongodb)

    @cached_property
    def matter_ai_summary_repository(self) -> LegalMatterAISummaryRepository:
        return LegalMatterAISummaryRepository(self._core_deps.mongodb)

    @cached_property
    def matter_source_ledger_repository(self) -> MatterSourceLedgerRepository:
        return MatterSourceLedgerRepository(self._core_deps.mongodb)

    @cached_property
    def legal_intelligence_repository(self) -> LegalIntelligenceRepository:
        return LegalIntelligenceRepository(self._core_deps.mongodb)

    @cached_property
    def legal_intelligence_judge_job_repository(self) -> LegalIntelligenceJudgeJobRepository:
        return LegalIntelligenceJudgeJobRepository(self._core_deps.mongodb)

    @cached_property
    def legal_intelligence_service(self) -> LegalCourtIntelligenceService:
        return LegalCourtIntelligenceService(
            settings=self._settings,
            rule_registry=LegalIntelligenceRuleRegistry(
                repository=self.legal_intelligence_repository,
                cache_ttl_seconds=self._settings.legal_intelligence_rule_cache_ttl_seconds,
            ),
            observation_writer=LegalIntelligenceObservationWriter(
                repository=self.legal_intelligence_repository,
            ),
        )

    @cached_property
    def court_data_adapter(self) -> EcourtsIndiaCourtDataAdapter:
        return EcourtsIndiaCourtDataAdapter(self._settings)

    @cached_property
    def court_data_provider(self) -> LegalCourtDataProvider:
        return EcourtsIndiaCourtDataProvider(self.court_data_adapter)

    @cached_property
    def order_pdf_transport(self) -> LegalOrderPdfTransportAdapter:
        return LegalOrderPdfTransportAdapter(self._settings)

    @cached_property
    def matter_ai_summary_transport(self) -> LegalMatterAISummaryTransportAdapter:
        return LegalMatterAISummaryTransportAdapter(self._settings)

    @cached_property
    def obligation_review_transport(self) -> LegalObligationReviewTransportAdapter:
        return LegalObligationReviewTransportAdapter(self._settings)

    @cached_property
    def readiness_service(self) -> LegalReadinessService:
        return LegalReadinessService(
            self.repository,
            self.snapshot_repository,
            self.timeline_repository,
            self.action_repository,
            self.change_signal_repository,
            self.readiness_repository,
            self._core_deps.document_repo,
        )

    @cached_property
    def sync_service(self) -> LegalMatterSyncService:
        return LegalMatterSyncService(
            self.repository,
            self.snapshot_repository,
            self.timeline_repository,
            self.action_repository,
            self.change_signal_repository,
            self.court_data_provider,
            self.matter_source_ledger_repository,
        )

    @cached_property
    def order_pdf_service(self) -> LegalOrderPdfDownloadService:
        return LegalOrderPdfDownloadService(
            settings=self._settings,
            document_service=self._core_deps.document_service,
            processing_trigger_service=self._core_deps.document_processing_trigger_service,
            matter_repository=self.repository,
            timeline_repository=self.timeline_repository,
            action_repository=self.action_repository,
            transport_adapter=self.order_pdf_transport,
        )

    @cached_property
    def service(self) -> LegalMatterService:
        return LegalMatterService(
            LegalMatterDependencies(
                repositories=LegalMatterRepositories(
                    matter=self.repository,
                    snapshots=self.snapshot_repository,
                    timeline=self.timeline_repository,
                    actions=self.action_repository,
                    change_signals=self.change_signal_repository,
                    readiness=self.readiness_repository,
                    documents=self._core_deps.document_repo,
                    projects=self._core_deps.project_repo,
                    extraction_runs=self.extraction_run_repository,
                    matter_ai_summaries=self.matter_ai_summary_repository,
                    matter_source_ledger=self.matter_source_ledger_repository,
                    intelligence=self.legal_intelligence_repository,
                    intelligence_judge_jobs=self.legal_intelligence_judge_job_repository,
                ),
                settings=self._settings,
                court_data_provider=self.court_data_provider,
                collaborators=LegalMatterCollaborators(
                    readiness=self.readiness_service,
                    sync=self.sync_service,
                    resource_counter=self._core_deps.resource_counter_service,
                    projects=self._core_deps.project_service,
                    documents=self._core_deps.document_service,
                    order_pdfs=self.order_pdf_service,
                    context_engine=self._core_deps.context_engine,
                    matter_ai_summary_transport=self.matter_ai_summary_transport,
                    obligation_review_transport=self.obligation_review_transport,
                    legal_intelligence=self.legal_intelligence_service,
                ),
            )
        )


@lru_cache
def get_legal_container() -> LegalVerticalContainer:
    """Return the warm-reusable Legal vertical container."""
    return LegalVerticalContainer()
