"""Legal vertical dependency wiring and scope guard."""

from dataclasses import dataclass
from functools import cached_property, lru_cache
from typing import Any

from fastapi import Depends, HTTPException, status

from api.v1.auth.dependencies import get_current_user
from api.v1.business_mode.dependencies import get_business_mode_bundle
from config.settings import get_settings
from container import get_container

from .adapters import EcourtsIndiaCourtDataAdapter, IndianKanoonLegalResearchAdapter
from .extraction_repository import LegalAIExtractionRunRepository
from .order_pdf_service import LegalOrderPdfDownloadService
from .repository import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtImportRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from .readiness_repository import LegalReadinessPacketRepository
from .readiness_service import LegalReadinessService
from .service import LegalMatterService
from .sync_service import LegalMatterSyncService


@dataclass(frozen=True)
class LegalScope:
    user_id: str
    business_id: str
    user: dict[str, Any]


class LegalVerticalContainer:
    """Small vertical-local container backed by core Business Service adapters."""

    def __init__(self):
        self._core = get_container()
        self._settings = get_settings()

    @cached_property
    def repository(self) -> LegalMatterRepository:
        return LegalMatterRepository(self._core.mongodb)

    @cached_property
    def import_repository(self) -> LegalCourtImportRepository:
        return LegalCourtImportRepository(self._core.mongodb)

    @cached_property
    def timeline_repository(self) -> LegalTimelineRepository:
        return LegalTimelineRepository(self._core.mongodb)

    @cached_property
    def action_repository(self) -> LegalActionLedgerRepository:
        return LegalActionLedgerRepository(self._core.mongodb)

    @cached_property
    def change_signal_repository(self) -> LegalChangeSignalRepository:
        return LegalChangeSignalRepository(self._core.mongodb)

    @cached_property
    def readiness_repository(self) -> LegalReadinessPacketRepository:
        return LegalReadinessPacketRepository(self._core.mongodb)

    @cached_property
    def extraction_run_repository(self) -> LegalAIExtractionRunRepository:
        return LegalAIExtractionRunRepository(self._core.mongodb)

    @cached_property
    def court_data_provider(self) -> EcourtsIndiaCourtDataAdapter:
        return EcourtsIndiaCourtDataAdapter(self._settings)

    @cached_property
    def legal_research_provider(self) -> IndianKanoonLegalResearchAdapter:
        return IndianKanoonLegalResearchAdapter(self._settings)

    @cached_property
    def readiness_service(self) -> LegalReadinessService:
        return LegalReadinessService(
            self.repository,
            self.import_repository,
            self.timeline_repository,
            self.action_repository,
            self.change_signal_repository,
            self.readiness_repository,
            self._core.document_repo,
        )

    @cached_property
    def sync_service(self) -> LegalMatterSyncService:
        return LegalMatterSyncService(
            self.repository,
            self.import_repository,
            self.timeline_repository,
            self.action_repository,
            self.change_signal_repository,
            self.court_data_provider,
        )

    @cached_property
    def order_pdf_service(self) -> LegalOrderPdfDownloadService:
        return LegalOrderPdfDownloadService(
            settings=self._settings,
            document_service=self._core.document_service,
            matter_repository=self.repository,
            timeline_repository=self.timeline_repository,
            action_repository=self.action_repository,
        )

    @cached_property
    def service(self) -> LegalMatterService:
        return LegalMatterService(
            self.repository,
            self.import_repository,
            self.timeline_repository,
            self.action_repository,
            self.change_signal_repository,
            self.readiness_repository,
            self._core.document_repo,
            self._core.project_repo,
            self._settings,
            self.court_data_provider,
            self.legal_research_provider,
            self.readiness_service,
            self.sync_service,
            get_business_mode_bundle().resource_counter_service,
            self.extraction_run_repository,
            self._core.project_service,
            self._core.document_service,
            self.order_pdf_service,
            self._core.context_engine_adapter,
        )


@lru_cache
def get_legal_container() -> LegalVerticalContainer:
    return LegalVerticalContainer()


def get_legal_scope(current_user: dict[str, Any] = Depends(get_current_user)) -> LegalScope:
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A business profile is required to use the legal vertical",
        )

    profile = get_container().profile_service.get_profile(business_id)
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Business profile was not found",
        )

    if _profile_domain(profile) != "legal":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Legal vertical is only available for legal businesses",
        )

    return LegalScope(
        user_id=current_user.get("sub") or current_user.get("user_id") or "",
        business_id=business_id,
        user=current_user,
    )


def _profile_domain(profile: Any) -> str | None:
    if isinstance(profile, dict):
        return profile.get("domain")
    return getattr(profile, "domain", None)
