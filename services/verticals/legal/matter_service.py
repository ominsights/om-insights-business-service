"""Business logic for legal matters."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from time import perf_counter
from typing import Any
from uuid import uuid4

from shared_layer.logging import StructuredLogger

from adapters.context_engine_adapter import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from adapters.verticals.legal.contracts import LegalCourtDataProvider
from adapters.verticals.legal.exceptions import LegalProviderError
from models.business_mode.enums import PlanCode
from models.verticals.legal import (
    AIReadinessAugmentationResult,
    AIReadinessSectionCandidate,
    AugmentLegalReadinessRequest,
    ConfirmLegalMatterImportRequest,
    CreateLegalMatterRequest,
    ExtractLegalObligationsRequest,
    ImportLegalMatterPreviewRequest,
    LegalConfidenceLabel,
    LegalCourtOrderDraft,
    LegalDashboardCoverageGaps,
    LegalDashboardMatterSummary,
    LegalDashboardObligationSummary,
    LegalDashboardSummaryResponse,
    LegalHearingOutcomeResponse,
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalMatterImportConfirmResponse,
    LegalMatterImportDraft,
    LegalMatterImportPreviewResponse,
    LegalMatterImportRefreshResponse,
    LegalMatterSourceSnapshotResponse,
    LegalObligationCandidateDraft,
    LegalObligationExtractionRunResponse,
    LegalObligationRelevance,
    LegalObligationReviewStatus,
    LegalProofStatus,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    LegalReadinessPacketFeedbackRequest,
    LegalSourceCoverage,
    LinkLegalMatterDocumentsRequest,
    LinkLegalObligationProofDocumentsRequest,
    LinkLegalTimelineDocumentRequest,
    LogLegalHearingOutcomeRequest,
    ReviewLegalChangeSignalRequest,
    ReviewLegalObligationRequest,
    UpdateLegalMatterRequest,
    normalize_court_status,
)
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
from services.verticals.legal.extraction_validator import (
    LegalAIExtractionValidator,
    ValidationOutcome,
)
from services.verticals.legal.matter_status_policy import (
    counts_against_active_matter_limit,
)
from services.verticals.legal.observability import (
    log_provider_failure,
    log_provider_snapshot,
    stable_log_id,
)
from services.verticals.legal.policies.case_lifecycle import build_case_lifecycle_signal
from services.verticals.legal.policies.change_signal_policy import (
    reviewable_change_signals_for_matter,
)
from services.verticals.legal.policies.court_practitioner_signals import (
    status_text_as_proceeding_stage,
)
from services.verticals.legal.readiness_service import LegalReadinessService
from services.verticals.legal.sync_service import LegalMatterSyncService

SNAPSHOT_SECRET_KEY_PARTS = (
    "token",
    "authorization",
    "api_key",
    "apikey",
    "password",
    "secret",
    "credential",
)

LEGAL_AI_TOKEN_BUDGETS: dict[str, dict[str, int]] = {
    "free": {"readiness_augmentation": 4000, "obligation_extraction": 2000},
    "starter": {"readiness_augmentation": 8000, "obligation_extraction": 4000},
    "professional": {"readiness_augmentation": 16000, "obligation_extraction": 8000},
    "chambers": {"readiness_augmentation": 32000, "obligation_extraction": 16000},
    "enterprise": {"readiness_augmentation": -1, "obligation_extraction": -1},
}

CNR_IMPORT_REFRESH_RETRY_AFTER_SECONDS = 10
CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS = 30

logger = StructuredLogger.get_logger("business-service")


class LegalMatterService:
    """Service layer for matter lifecycle operations."""

    def __init__(
        self,
        repository: LegalMatterRepository,
        import_repository: LegalCourtImportRepository,
        timeline_repository: LegalTimelineRepository,
        action_repository: LegalActionLedgerRepository,
        change_signal_repository: LegalChangeSignalRepository,
        readiness_repository: LegalReadinessPacketRepository,
        document_repository: DocumentRepository,
        project_repository: ProjectRepository,
        settings: LegalVerticalSettings,
        court_data_provider: LegalCourtDataProvider | None = None,
        readiness_service: LegalReadinessService | None = None,
        sync_service: LegalMatterSyncService | None = None,
        resource_counter_service: Any | None = None,
        extraction_run_repository: Any | None = None,
        project_service: Any | None = None,
        document_service: Any | None = None,
        order_pdf_service: Any | None = None,
        context_engine_adapter: Any | None = None,
        extraction_validator: LegalAIExtractionValidator | None = None,
    ):
        self.repository = repository
        self.import_repository = import_repository
        self.timeline_repository = timeline_repository
        self.action_repository = action_repository
        self.change_signal_repository = change_signal_repository
        self.readiness_repository = readiness_repository
        self.document_repository = document_repository
        self.project_repository = project_repository
        self.settings = settings
        self.court_data_provider = court_data_provider
        self.resource_counter_service = resource_counter_service
        self.extraction_run_repository = extraction_run_repository
        self.project_service = project_service
        self.document_service = document_service
        self.order_pdf_service = order_pdf_service
        self.context_engine_adapter = context_engine_adapter
        self.extraction_validator = extraction_validator or LegalAIExtractionValidator()
        self.readiness_service = readiness_service or LegalReadinessService(
            repository,
            import_repository,
            timeline_repository,
            action_repository,
            change_signal_repository,
            readiness_repository,
            document_repository,
        )
        self.sync_service = sync_service or LegalMatterSyncService(
            repository,
            import_repository,
            timeline_repository,
            action_repository,
            change_signal_repository,
            court_data_provider,
        )

    def list_matters(
        self,
        business_id: str,
        *,
        status: str | None,
        query_text: str | None,
        page: int,
        page_size: int,
        date_filter: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        next_date_from, next_date_to = self._matter_list_next_date_range(date_filter)
        matters, total = self.repository.list(
            business_id,
            status=status,
            query_text=query_text,
            next_date_from=next_date_from,
            next_date_to=next_date_to,
            page=page,
            page_size=page_size,
        )
        matters = self._with_change_signal_counts(business_id, matters)
        return (
            self._with_case_lifecycle_signals(
                business_id, matters, include_matter_graph=False
            ),
            total,
        )

    def _matter_list_next_date_range(
        self,
        date_filter: str | None,
        *,
        today: date | None = None,
    ) -> tuple[str | None, str | None]:
        if not date_filter:
            return None, None
        today = today or datetime.now(timezone.utc).date()
        if date_filter == "today":
            today_iso = today.isoformat()
            return today_iso, today_iso
        if date_filter == "week":
            return today.isoformat(), (today + timedelta(days=7)).isoformat()
        if date_filter == "this_month":
            return today.isoformat(), self._month_end(today).isoformat()
        if date_filter == "next_month":
            next_month_start = self._next_month_start(today)
            return (
                next_month_start.isoformat(),
                self._month_end(next_month_start).isoformat(),
            )
        return None, None

    def _next_month_start(self, day: date) -> date:
        if day.month == 12:
            return date(day.year + 1, 1, 1)
        return date(day.year, day.month + 1, 1)

    def _month_end(self, day: date) -> date:
        return self._next_month_start(day) - timedelta(days=1)

    def create_matter(
        self, business_id: str, payload: CreateLegalMatterRequest
    ) -> dict[str, Any]:
        self._validate_links(
            business_id,
            linked_project_id=payload.linked_project_id,
            linked_document_ids=payload.linked_document_ids,
        )
        matter = self.repository.create(business_id, payload)
        if self._counts_against_active_matter_limit(matter.get("status")):
            self._record_active_matter_delta(
                business_id=business_id,
                matter_id=matter["matter_id"],
                delta=1,
                source="vertical_legal_matter_create",
            )
        return (
            self._enrich_matter_for_detail(business_id, matter["matter_id"]) or matter
        )

    def get_matter(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return None
        matter = self._with_change_signal_counts(business_id, [matter])[0]
        return self._with_case_lifecycle_signals(
            business_id, [matter], include_matter_graph=True
        )[0]

    def update_matter(
        self,
        business_id: str,
        matter_id: str,
        payload: UpdateLegalMatterRequest,
    ) -> dict[str, Any] | None:
        self._ensure_matter_editable(business_id, matter_id)
        current_matter = self.repository.find_by_id(business_id, matter_id)
        values = payload.model_dump(exclude_unset=True)
        self._validate_links(
            business_id,
            linked_project_id=values.get("linked_project_id"),
            linked_document_ids=values.get("linked_document_ids"),
        )
        updated_matter = self.repository.update(business_id, matter_id, payload)
        self._record_active_matter_transition(
            business_id=business_id,
            matter_id=matter_id,
            before=current_matter,
            after=updated_matter,
            source="vertical_legal_matter_status_update",
        )
        return self._enrich_matter_for_detail(business_id, matter_id) or updated_matter

    def delete_matter(self, business_id: str, matter_id: str) -> bool:
        """Hard-delete a matter and all its associated data."""
        self._ensure_matter_exists(business_id, matter_id)
        current_matter = self.repository.find_by_id(business_id, matter_id)
        matter = self.repository.hard_delete(business_id, matter_id)
        if not matter:
            return False

        # Store lightweight tombstone for 60-day dedup safety
        if matter.get("cnr_number"):
            self.repository.create_deletion_tombstone(business_id, matter)

        # Cascade hard-delete all associated data
        self.timeline_repository.hard_delete_by_matter(business_id, matter_id)
        self.action_repository.hard_delete_by_matter(business_id, matter_id)
        self.change_signal_repository.hard_delete_by_matter(business_id, matter_id)
        self.import_repository.hard_delete_by_matter(business_id, matter_id)
        self.readiness_repository.hard_delete_by_matter(business_id, matter_id)

        # Delete the matter's project and documents
        project_id = matter.get("linked_project_id")
        if project_id and self.project_service:
            try:
                self.project_service.delete_project(project_id, business_id)
            except Exception as exc:
                logger.warning(
                    "legal_matter_project_delete_failed",
                    business_id=business_id,
                    matter_id=matter_id,
                    project_id=project_id,
                    error=str(exc),
                )

        if self._counts_against_active_matter_limit(
            (current_matter or {}).get("status")
        ):
            self._record_active_matter_delta(
                business_id=business_id,
                matter_id=matter_id,
                delta=-1,
                source="vertical_legal_matter_delete",
            )

        logger.info(
            "Legal matter hard-deleted",
            component="LegalMatterService",
            operation="delete_matter",
            business_id=business_id,
            matter_id=matter_id,
            cnr_number=matter.get("cnr_number"),
        )
        return True

    def archive_matter(self, business_id: str, matter_id: str) -> bool:
        """Backward-compatible alias; legal beta delete semantics are hard-delete."""
        return self.delete_matter(business_id, matter_id)

    def link_documents(
        self,
        business_id: str,
        matter_id: str,
        payload: LinkLegalMatterDocumentsRequest,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        linked_documents = payload.normalized_links()
        self._validate_documents_for_matter_link(
            business_id,
            [link.document_id for link in linked_documents],
        )
        matter = self.repository.link_documents(
            business_id,
            matter_id,
            linked_documents,
        )
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )
        return self._enrich_matter_for_detail(business_id, matter_id) or matter

    async def check_for_updates(
        self,
        business_id: str,
        matter_id: str,
    ):
        self._ensure_matter_editable(business_id, matter_id)
        result = await self.sync_service.check_for_updates(
            business_id=business_id,
            matter_id=matter_id,
            request_id=self._request_id(business_id, "check-updates"),
        )
        snapshot_id = getattr(result, "snapshot_id", None)
        if snapshot_id:
            matter = (
                result.matter.model_dump(mode="json")
                if hasattr(result.matter, "model_dump")
                else result.matter
            )
            project_id = self._ensure_matter_project(
                business_id=business_id,
                matter=matter,
            )
            self._dispatch_order_pdf_downloads_from_snapshot(
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
                project_id=project_id,
            )
        enriched_matter = self._enrich_matter_for_detail(business_id, matter_id)
        if enriched_matter and hasattr(result, "model_copy"):
            result = result.__class__.model_validate(
                {
                    **result.model_dump(mode="json"),
                    "matter": enriched_matter,
                }
            )
        return result

    async def preview_import_from_cnr(
        self,
        business_id: str,
        payload: ImportLegalMatterPreviewRequest,
    ) -> LegalMatterImportPreviewResponse | LegalMatterImportRefreshResponse:
        provider = self._court_provider()
        cnr_number = payload.cnr_number.strip().upper()
        request_id = self._request_id(business_id, "import-preview")
        try:
            result = await provider.fetch_case_by_cnr(
                cnr_number,
                request_id=request_id,
                include_raw=True,
            )
        except LegalProviderError as exc:
            log_provider_failure(
                operation="legal_import_preview_provider_failed",
                business_id=business_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="import_cnr_preview",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                error=exc,
            )
            if exc.code != "LEGAL_PROVIDER_NOT_FOUND":
                raise
            if payload.refresh_if_missing:
                return await self._request_cnr_import_refresh(
                    business_id=business_id,
                    cnr_number=cnr_number,
                    provider=provider,
                )
            return self._cnr_import_refresh_pending(
                cnr_number=cnr_number,
                message="Court record is still being refreshed. We will check again shortly.",
                warning_code=exc.code,
                warning_message=exc.message,
            )
        obligations = self._candidate_obligations_for_orders(result.get("orders") or [])
        normalized_payload = self._normalized_import_payload(result, obligations)
        snapshot_model = result["snapshot"]
        snapshot = self.import_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_preview",
            provider_request_id=snapshot_model.provider_request_id,
            request_hash=snapshot_model.request_hash,
            raw_payload=snapshot_model.raw_payload,
            normalized_payload=normalized_payload,
            warnings=[
                warning.model_dump(mode="json")
                for warning in result.get("warnings") or []
            ],
        )
        log_provider_snapshot(
            operation="legal_import_preview_snapshot_stored",
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_preview",
            request_id=request_id,
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "timeline_event_count": len(result.get("timeline_events") or []),
                "order_count": len(result.get("orders") or []),
                "obligation_candidate_count": len(obligations),
                "change_signal_count": len(result.get("change_signals") or []),
            },
        )
        matter = result["matter"].model_copy(
            update={"raw_snapshot_id": snapshot["snapshot_id"]}
        )
        return LegalMatterImportPreviewResponse(
            snapshot_id=snapshot["snapshot_id"],
            snapshot_expires_at=snapshot["expires_at"],
            provider=LegalProviderSource.ecourts_india,
            matter=matter,
            timeline_events=result.get("timeline_events") or [],
            orders=result.get("orders") or [],
            obligation_candidates=obligations,
            change_signals=result.get("change_signals") or [],
            warnings=result.get("warnings") or [],
        )

    async def _request_cnr_import_refresh(
        self,
        *,
        business_id: str,
        cnr_number: str,
        provider: LegalCourtDataProvider,
    ) -> LegalMatterImportRefreshResponse:
        request_id = self._request_id(business_id, "import-refresh")
        refresh_result = await provider.request_case_refresh(
            cnr_number,
            request_id=request_id,
            include_raw=True,
        )
        snapshot_model = refresh_result.get("snapshot")
        normalized_payload = {
            "status": "refresh_requested",
            "cnr_number": cnr_number,
            "retry_after_seconds": self._bounded_retry_after(
                refresh_result.get("retry_after_seconds")
            ),
        }
        snapshot = self.import_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_refresh",
            provider_request_id=self._snapshot_value(
                snapshot_model, "provider_request_id"
            ),
            request_hash=self._snapshot_value(snapshot_model, "request_hash"),
            raw_payload=self._snapshot_value(snapshot_model, "raw_payload"),
            normalized_payload=normalized_payload,
            warnings=[
                self._dump_model(warning)
                for warning in refresh_result.get("warnings") or []
            ],
            status="refresh_requested",
        )
        log_provider_snapshot(
            operation="legal_import_refresh_request_snapshot_stored",
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_refresh",
            request_id=request_id,
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "refresh_requested": True,
                "retry_after_seconds": normalized_payload["retry_after_seconds"],
            },
        )
        return LegalMatterImportRefreshResponse(
            status="refresh_requested",
            cnr_number=cnr_number,
            provider=LegalProviderSource.ecourts_india,
            message="Court record is being refreshed. This usually takes 10-30 seconds.",
            checked_at=datetime.now(timezone.utc),
            retry_after_seconds=normalized_payload["retry_after_seconds"],
            max_wait_seconds=CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS,
            snapshot_id=snapshot["snapshot_id"],
            warnings=refresh_result.get("warnings") or [],
        )

    def _cnr_import_refresh_pending(
        self,
        *,
        cnr_number: str,
        message: str,
        warning_code: str,
        warning_message: str,
    ) -> LegalMatterImportRefreshResponse:
        return LegalMatterImportRefreshResponse(
            status="refresh_pending",
            cnr_number=cnr_number,
            provider=LegalProviderSource.ecourts_india,
            message=message,
            checked_at=datetime.now(timezone.utc),
            retry_after_seconds=CNR_IMPORT_REFRESH_RETRY_AFTER_SECONDS,
            max_wait_seconds=CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS,
            warnings=[
                LegalProviderWarning(
                    code=warning_code,
                    message=warning_message,
                    field="cnr_number",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            ],
        )

    def confirm_import_from_snapshot(
        self,
        business_id: str,
        payload: ConfirmLegalMatterImportRequest,
    ) -> LegalMatterImportConfirmResponse:
        existing = self.repository.find_by_import_snapshot(
            business_id, payload.snapshot_id
        )
        if existing:
            project_id = self._ensure_matter_project(
                business_id=business_id,
                matter=existing,
            )
            if project_id and existing.get("linked_project_id") != project_id:
                existing = (
                    self.repository.find_by_id(business_id, existing["matter_id"])
                    or existing
                )
            self._dispatch_order_pdf_downloads_from_snapshot(
                business_id=business_id,
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                project_id=project_id or existing.get("linked_project_id"),
            )
            existing = (
                self._enrich_matter_for_detail(business_id, existing["matter_id"])
                or existing
            )
            return LegalMatterImportConfirmResponse(
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                matter=existing,
                timeline_count=len(
                    self.timeline_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
                obligation_count=len(
                    self.action_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
                change_signal_count=len(
                    self.change_signal_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
            )

        snapshot = self.import_repository.find_by_id(business_id, payload.snapshot_id)
        if not snapshot:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="The import preview was not found or has expired",
                provider=LegalProviderSource.ecourts_india.value,
                status_code=404,
            )

        normalized = self._normalized_payload_from_snapshot(snapshot)
        matter_draft = LegalMatterImportDraft.model_validate(
            normalized.get("matter") or {}
        )
        matter_payload = payload.matter or self._matter_payload_from_import(
            matter_draft
        )
        if payload.client_role and not payload.matter:
            matter_payload = matter_payload.model_copy(
                update={"client_role": payload.client_role}
            )
        if matter_payload.cnr_number:
            duplicate = self.repository.find_active_by_cnr(
                business_id, matter_payload.cnr_number
            )
            if duplicate:
                return self._confirm_existing_matter_for_snapshot(
                    business_id=business_id,
                    matter=duplicate,
                    snapshot_id=payload.snapshot_id,
                )

            # Check if this CNR was recently deleted — warn but allow re-import
            tombstone = self.repository.find_deleted_by_cnr(
                business_id, matter_payload.cnr_number
            )
            if tombstone:
                logger.info(
                    "Re-importing previously deleted CNR",
                    component="LegalMatterService",
                    operation="confirm_import",
                    business_id=business_id,
                    cnr_number=matter_payload.cnr_number,
                    deleted_at=tombstone.get("deleted_at"),
                )

        matter = self.repository.create_from_import(
            business_id,
            matter_payload,
            snapshot_id=payload.snapshot_id,
            provider=snapshot["provider"],
        )
        matter_id = matter["matter_id"]
        project_id = self._ensure_matter_project(
            business_id=business_id,
            matter=matter,
        )
        if project_id:
            matter = self.repository.find_by_id(business_id, matter_id) or matter
        if self._counts_against_active_matter_limit(matter.get("status")):
            self._record_active_matter_delta(
                business_id=business_id,
                matter_id=matter_id,
                delta=1,
                source="vertical_legal_matter_import",
            )
        self.import_repository.mark_confirmed(
            business_id, payload.snapshot_id, matter_id
        )
        timeline = self.timeline_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            events=normalized.get("timeline_events") or [],
        )
        obligations = self.action_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            actions=normalized.get("obligation_candidates") or [],
        )
        change_signals = self.change_signal_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            changes=normalized.get("change_signals") or [],
        )
        self._dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=matter.get("linked_project_id") or project_id,
            orders=normalized.get("orders") or [],
        )
        matter = self._enrich_matter_for_detail(business_id, matter_id) or matter
        return LegalMatterImportConfirmResponse(
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            matter=matter,
            timeline_count=len(timeline),
            obligation_count=len(obligations),
            change_signal_count=len(change_signals),
        )

    def _confirm_existing_matter_for_snapshot(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        snapshot_id: str,
    ) -> LegalMatterImportConfirmResponse:
        project_id = self._ensure_matter_project(business_id=business_id, matter=matter)
        if project_id and matter.get("linked_project_id") != project_id:
            matter = (
                self.repository.find_by_id(business_id, matter["matter_id"]) or matter
            )
        self.import_repository.mark_confirmed(
            business_id, snapshot_id, matter["matter_id"]
        )
        self._dispatch_order_pdf_downloads_from_snapshot(
            business_id=business_id,
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            project_id=project_id or matter.get("linked_project_id"),
        )
        matter = (
            self._enrich_matter_for_detail(business_id, matter["matter_id"]) or matter
        )
        return LegalMatterImportConfirmResponse(
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            matter=matter,
            timeline_count=len(
                self.timeline_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
            obligation_count=len(
                self.action_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
            change_signal_count=len(
                self.change_signal_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
        )

    def list_timeline(self, business_id: str, matter_id: str) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.timeline_repository.list_by_matter(
            business_id=business_id, matter_id=matter_id
        )

    def link_timeline_document(
        self,
        business_id: str,
        matter_id: str,
        event_id: str,
        payload: LinkLegalTimelineDocumentRequest,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        self._validate_documents_for_matter_link(business_id, [payload.document_id])
        self.repository.append_document_link(
            business_id,
            matter_id,
            LegalMatterDocumentLink(
                document_id=payload.document_id,
                role=payload.role or LegalMatterDocumentRole.order,
            ),
        )
        event = self.timeline_repository.link_document_by_event_id(
            business_id=business_id,
            matter_id=matter_id,
            event_id=event_id,
            document_id=payload.document_id,
        )
        if not event:
            raise LegalProviderError(
                code="LEGAL_TIMELINE_EVENT_NOT_FOUND",
                message="Legal timeline event was not found",
                provider="legal",
                status_code=404,
            )
        return event

    def unlink_timeline_document(
        self,
        business_id: str,
        matter_id: str,
        event_id: str,
        document_id: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        event = self.timeline_repository.unlink_document_by_event_id(
            business_id=business_id,
            matter_id=matter_id,
            event_id=event_id,
            document_id=document_id,
        )
        if not event:
            raise LegalProviderError(
                code="LEGAL_TIMELINE_EVENT_NOT_FOUND",
                message="Legal timeline event was not found",
                provider="legal",
                status_code=404,
            )
        return event

    def list_obligations(
        self,
        business_id: str,
        matter_id: str,
        *,
        include_dismissed: bool = False,
    ) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
            include_dismissed=include_dismissed,
        )

    def review_obligation(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        payload: ReviewLegalObligationRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        action = self.action_repository.review_action(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            review_status=payload.normalized_review_status(),
            reviewed_by=reviewed_by,
            description=payload.description,
            review_note=payload.review_note,
            lifecycle_status=(
                str(payload.lifecycle_status) if payload.lifecycle_status else None
            ),
        )
        if not action:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        provenance = action.get("provenance") or {}
        logger.info(
            "Legal AI candidate reviewed",
            component="LegalMatterService",
            operation="candidate_reviewed",
            business_id=business_id,
            matter_id=matter_id,
            run_id=provenance.get("extraction_run_id"),
            candidate_id=action_id,
            review_state=action.get("review_state"),
            user_id=reviewed_by,
        )
        return action

    def restore_obligation(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        *,
        restored_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        action = self.action_repository.restore_dismissed_action(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            restored_by=restored_by,
        )
        if not action:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Dismissed legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        return action

    def link_obligation_proof_documents(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        payload: LinkLegalObligationProofDocumentsRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        matter = self._get_matter_or_raise(business_id, matter_id)
        linked_document_ids = set(matter.get("linked_document_ids") or [])
        proof_document_ids = payload.proof_document_ids
        missing_links = [
            document_id
            for document_id in proof_document_ids
            if document_id not in linked_document_ids
        ]
        if missing_links:
            raise LegalProviderError(
                code="LEGAL_PROOF_DOCUMENT_NOT_LINKED",
                message="Proof documents must be linked to this matter first",
                provider="legal",
                status_code=400,
            )
        self._validate_documents_for_matter_link(business_id, proof_document_ids)
        proof_status = self._proof_status_for_documents(business_id, proof_document_ids)
        obligation = self.action_repository.update_proof_documents(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            proof_document_ids=proof_document_ids,
            reviewed_by=reviewed_by,
            proof_status=proof_status,
        )
        if not obligation:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        return obligation

    def unlink_obligation_proof_document(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        document_id: str,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        current = next(
            (
                obligation
                for obligation in obligations
                if obligation.get("action_id") == action_id
            ),
            None,
        )
        if not current:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        proof_document_ids = [
            proof_document_id
            for proof_document_id in current.get("proof_document_ids") or []
            if proof_document_id != document_id
        ]
        obligation = self.action_repository.update_proof_documents(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            proof_document_ids=proof_document_ids,
            reviewed_by=reviewed_by,
            proof_status=self._proof_status_for_documents(
                business_id, proof_document_ids
            ),
        )
        if not obligation:
            raise LegalProviderError(
                code="LEGAL_OBLIGATION_NOT_FOUND",
                message="Legal obligation was not found",
                provider="legal",
                status_code=404,
            )
        return obligation

    def log_hearing_outcome(
        self,
        business_id: str,
        matter_id: str,
        payload: LogLegalHearingOutcomeRequest,
        *,
        created_by: str,
    ) -> LegalHearingOutcomeResponse:
        self._ensure_matter_editable(business_id, matter_id)
        matter = self._get_matter_or_raise(business_id, matter_id)
        if payload.document_ids:
            self._validate_documents_for_matter_link(business_id, payload.document_ids)
            for document_id in payload.document_ids:
                self.repository.append_document_link(
                    business_id,
                    matter_id,
                    LegalMatterDocumentLink(
                        document_id=document_id,
                        role=LegalMatterDocumentRole.note,
                    ),
                )

        source_ref = f"post_hearing:{datetime.now(timezone.utc).isoformat()}"
        if payload.event_id:
            event = self.timeline_repository.annotate_event_note(
                business_id=business_id,
                matter_id=matter_id,
                event_id=payload.event_id,
                note=payload.outcome,
                directions=payload.directions,
                document_ids=payload.document_ids,
                updated_by=created_by,
            )
            if not event:
                raise LegalProviderError(
                    code="LEGAL_TIMELINE_EVENT_NOT_FOUND",
                    message="Legal timeline event was not found",
                    provider="legal",
                    status_code=404,
                )
            source_ref = event.get("source_ref") or source_ref
        else:
            event = self.timeline_repository.create_one(
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=None,
                event={
                    "event_type": "hearing_outcome",
                    "event_date": payload.hearing_date.isoformat(),
                    "title": "Hearing outcome",
                    "description": payload.outcome,
                    "source_type": "lawyer_note",
                    "source_ref": source_ref,
                    "linked_document_id": (
                        payload.document_ids[0] if payload.document_ids else None
                    ),
                    "linked_document_ids": payload.document_ids,
                    "hearing_note": payload.outcome,
                    "note_document_ids": payload.document_ids,
                    "note_directions": payload.directions,
                    "note_updated_at": datetime.now(timezone.utc),
                    "note_updated_by": created_by,
                    "confidence": 1.0,
                    "review_status": "verified",
                    "trust_state": "user_verified",
                    "created_by": created_by,
                },
            )
        direction_actions = [
            {
                "action_type": "post_hearing_direction",
                "description": direction,
                "responsible_party": None,
                "owner_user_id": None,
                "due_date": (
                    payload.next_date.isoformat() if payload.next_date else None
                ),
                "priority": "normal",
                "status": "needs_review",
                "source_event_id": event.get("event_id"),
                "source_order_id": None,
                "source_document_id": (
                    payload.document_ids[0] if payload.document_ids else None
                ),
                "source_ref": source_ref,
                "proof_required": "Link proof or filing document when available",
                "proof_document_ids": payload.document_ids,
                "confidence": 1.0,
                "review_status": "unreviewed",
                "trust_state": "user_verified",
                "client_safe_summary": None,
                "review_metadata": {"created_from": "post_hearing_quick_capture"},
            }
            for direction in payload.directions
        ]
        obligation_candidates = self.action_repository.replace_post_hearing_directions(
            business_id=business_id,
            matter_id=matter_id,
            source_event_id=event["event_id"],
            snapshot_id=None,
            actions=direction_actions,
        )
        if self._should_update_next_date_from_hearing_note(matter, payload):
            matter = (
                self.repository.update_next_date_from_hearing_note(
                    business_id,
                    matter_id,
                    next_date=payload.next_date.isoformat(),
                )
                or matter
            )
        matter = self._enrich_matter_for_detail(business_id, matter_id) or matter
        return LegalHearingOutcomeResponse(
            matter=matter,
            timeline_event=event,
            obligation_candidates=obligation_candidates,
        )

    def list_change_signals(
        self, business_id: str, matter_id: str
    ) -> list[dict[str, Any]]:
        matter = self._get_matter_or_raise(business_id, matter_id)
        return reviewable_change_signals_for_matter(
            matter,
            self.change_signal_repository.list_by_matter(
                business_id=business_id, matter_id=matter_id
            ),
        )

    def review_change_signal(
        self,
        business_id: str,
        matter_id: str,
        change_id: str,
        payload: ReviewLegalChangeSignalRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        signal = self.change_signal_repository.review_signal(
            business_id=business_id,
            matter_id=matter_id,
            change_id=change_id,
            reviewed=payload.reviewed,
            reviewed_by=reviewed_by,
            review_note=payload.review_note,
        )
        if not signal:
            raise LegalProviderError(
                code="LEGAL_CHANGE_SIGNAL_NOT_FOUND",
                message="Legal change signal was not found",
                provider="legal",
                status_code=404,
            )
        return signal

    def prepare_readiness_packet(
        self,
        business_id: str,
        matter_id: str,
        *,
        generated_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        return self.readiness_service.prepare_packet(
            business_id,
            matter_id,
            generated_by=generated_by,
        )

    def prepare_readiness_packet_with_ai(
        self,
        business_id: str,
        matter_id: str,
        *,
        generated_by: str,
        ce_available: bool = True,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        return self.readiness_service.prepare_readiness_packet_with_ai(
            business_id,
            matter_id,
            generated_by=generated_by,
            ce_available=ce_available,
        )

    def augment_readiness_packet(
        self,
        business_id: str,
        matter_id: str,
        payload: AugmentLegalReadinessRequest,
        *,
        generated_by: str,
        plan_code: PlanCode | str,
    ) -> dict[str, Any]:
        """Progressively add sourced AI sections to an existing deterministic packet."""

        started_at = perf_counter()
        self._ensure_matter_editable(business_id, matter_id)
        matter = self._get_matter_or_raise(business_id, matter_id)
        base_packet = self._readiness_base_packet(
            business_id=business_id,
            matter_id=matter_id,
            packet_id=payload.base_packet_id,
            generated_by=generated_by,
        )
        document_ids = self.get_matter_document_scope(business_id, matter_id)
        run_id = f"readiness-{uuid4()}"
        if not document_ids:
            result = AIReadinessAugmentationResult(
                status="failed",
                degradation_level="full",
                degraded_reason="AI enhancement needs linked matter documents",
                degraded_sections=[
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ],
                sections=[],
            )
            return self.readiness_service.create_augmented_packet(
                base_packet,
                result,
                generated_by=generated_by,
                run_id=run_id,
                model_name=None,
            )
        if not self.context_engine_adapter:
            result = AIReadinessAugmentationResult(
                status="failed",
                degradation_level="full",
                degraded_reason="AI enhancement unavailable",
                degraded_sections=[
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ],
                sections=[],
            )
            return self.readiness_service.create_augmented_packet(
                base_packet,
                result,
                generated_by=generated_by,
                run_id=run_id,
                model_name=None,
            )

        token_budget = self.derive_token_budget(plan_code, "readiness_augmentation")
        matter_context = self.readiness_service.build_matter_readiness_context(
            business_id, matter_id
        )
        matter_context_payload = matter_context.model_dump(mode="json")
        context_stats = self._readiness_context_stats(matter_context_payload)
        logger.info(
            "Legal readiness augmentation attempted",
            component="LegalMatterService",
            operation="readiness_augmentation_attempted",
            business_id=business_id,
            matter_id=matter_id,
            document_count=len(document_ids),
            token_budget=token_budget,
            context_payload_bytes=context_stats["payload_bytes"],
            context_counts=context_stats["counts"],
        )
        ce_payload = {
            "business_id": business_id,
            "user_id": generated_by,
            "domain": "legal",
            "tier": self._ce_tier_for_plan(plan_code),
            "document_ids": document_ids,
            "project_id": (matter.get("linked_project_id") or None),
            "query": self._build_readiness_augmentation_query(
                matter_context=matter_context_payload,
                document_ids=document_ids,
            ),
            "response_mode": "raw_json",
            "token_budget": token_budget,
            "active_tools": ["legal_readiness_augmentation"],
            "request_id": run_id,
            "metadata": {
                "operation": "structured_extraction",
                "vertical": "legal",
                "matter_id": matter_id,
                "readiness_packet_id": base_packet.get("packet_id"),
                "matter_context": matter_context_payload,
                "context_stats": context_stats,
            },
        }
        try:
            ce_response = self.context_engine_adapter.extract_structured(
                ce_payload, request_id=run_id
            )
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            result = AIReadinessAugmentationResult(
                status="failed",
                degradation_level="full",
                degraded_reason=str(exc),
                degraded_sections=[
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ],
                sections=[],
            )
            return self.readiness_service.create_augmented_packet(
                base_packet,
                result,
                generated_by=generated_by,
                run_id=run_id,
                model_name=None,
            )

        result = self._readiness_augmentation_result_from_ce(
            ce_response=ce_response,
            document_ids=document_ids,
        )
        result.token_usage.update(
            {
                "latency_ms": int((perf_counter() - started_at) * 1000),
                "token_budget": token_budget,
            }
        )
        return self.readiness_service.create_augmented_packet(
            base_packet,
            result,
            generated_by=generated_by,
            run_id=run_id,
            model_name=result.model_name or ce_response.get("model_name"),
        )

    def get_matter_document_scope(self, business_id: str, matter_id: str) -> list[str]:
        """Return exact document IDs CE/MCP may use for this matter-scoped operation."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        return list(matter.get("linked_document_ids") or [])

    def build_matter_record_ask_context(
        self, business_id: str, matter_id: str
    ) -> dict[str, Any]:
        """Return the bounded, prompt-visible context for Matter Record Ask V1."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        lifecycle = build_case_lifecycle_signal(
            matter,
            timeline=timeline,
            obligations=obligations,
        )
        all_document_ids = list(matter.get("linked_document_ids") or [])
        document_ids, skipped_document_ids = self._ready_document_ids_for_extraction(
            business_id=business_id,
            document_ids=all_document_ids,
        )
        recent_events = self._matter_ask_recent_events(timeline)
        verified_obligations = self._matter_ask_verified_obligations(obligations)
        source_coverage = {
            "linked_document_count": len(document_ids),
            "skipped_unready_document_count": len(skipped_document_ids),
            "timeline_event_count": len(timeline),
            "verified_obligation_count": len(verified_obligations),
        }

        prompt_lines = [
            "Matter record context for this question. Use only this matter context "
            "and linked matter document search results.",
            f"Matter: {matter.get('title') or 'Untitled matter'}",
            f"Court: {matter.get('court_name') or 'Not set'}",
            f"Your client: {matter.get('client_name') or 'Not set'} ({matter.get('client_role') or 'role not set'})",
            f"Opponent: {matter.get('opponent_name') or 'Not set'}",
            f"Status: {lifecycle.state}; next action: {lifecycle.next_action}",
            f"Next date: {matter.get('next_date') or 'No next date found'}",
        ]
        if recent_events:
            prompt_lines.append("Recent court timeline:")
            prompt_lines.extend(
                f"- {event['event_date'] or 'Date not set'}: {event['summary']}"
                for event in recent_events
            )
        if verified_obligations:
            prompt_lines.append("Verified directions:")
            prompt_lines.extend(
                f"- {obligation['summary']}" for obligation in verified_obligations
            )
        prompt_lines.extend(
            [
                "If the answer is not found in these matter sources, say: Not found in the linked matter sources.",
                "Do not use legal research, strategy advice, drafting, or other business documents "
                "for this matter-scoped answer.",
            ]
        )

        return {
            "matter_id": matter_id,
            "document_ids": document_ids,
            "prompt_context": "\n".join(prompt_lines),
            "source_coverage": source_coverage,
            "matter": {
                "title": matter.get("title"),
                "court_name": matter.get("court_name"),
                "client_role": matter.get("client_role"),
                "client_name": matter.get("client_name"),
                "opponent_name": matter.get("opponent_name"),
                "next_date": matter.get("next_date"),
                "case_lifecycle": lifecycle.model_dump(mode="json"),
            },
        }

    def derive_token_budget(self, plan_code: PlanCode | str, action: str) -> int:
        plan_value = (
            plan_code.value
            if isinstance(plan_code, PlanCode)
            else str(plan_code or "").lower()
        )
        return LEGAL_AI_TOKEN_BUDGETS.get(
            plan_value,
            LEGAL_AI_TOKEN_BUDGETS[PlanCode.FREE.value],
        ).get(action, 4000)

    def extract_obligations_from_orders(
        self,
        business_id: str,
        matter_id: str,
        payload: ExtractLegalObligationsRequest,
        *,
        requested_by: str,
        plan_code: PlanCode | str,
    ) -> LegalObligationExtractionRunResponse:
        started_at = perf_counter()
        self._ensure_matter_editable(business_id, matter_id)
        matter = self._get_matter_or_raise(business_id, matter_id)
        if not self.context_engine_adapter:
            raise LegalProviderError(
                code="LEGAL_AI_EXTRACTION_NOT_CONFIGURED",
                message="Legal obligation extraction is not configured",
                provider="legal",
                status_code=503,
            )
        if not self.extraction_run_repository:
            raise LegalProviderError(
                code="LEGAL_AI_EXTRACTION_REPOSITORY_NOT_CONFIGURED",
                message="Legal AI extraction is not configured",
                provider="legal",
                status_code=503,
            )

        document_ids = self._resolve_extraction_document_ids(
            matter, payload.document_ids
        )
        document_scope = set(self.get_matter_document_scope(business_id, matter_id))
        out_of_scope = [
            document_id
            for document_id in document_ids
            if document_id not in document_scope
        ]
        if out_of_scope:
            raise LegalProviderError(
                code="LEGAL_AI_DOCUMENT_SCOPE_VIOLATION",
                message="AI extraction can only use documents linked to this matter",
                provider="legal",
                status_code=400,
            )

        ready_document_ids, skipped_document_ids = (
            self._ready_document_ids_for_extraction(
                business_id=business_id,
                document_ids=document_ids,
            )
        )
        if not ready_document_ids:
            raise LegalProviderError(
                code="LEGAL_ORDER_DOCUMENTS_NOT_READY",
                message="No linked order documents are ready for obligation extraction",
                provider="legal",
                status_code=409,
            )

        tool_slug = "legal_order_obligation_extraction"
        scope_key = self.extraction_run_repository.document_scope_key(
            ready_document_ids
        )
        idempotency_key = (
            payload.idempotency_key or f"{tool_slug}:{matter_id}:{scope_key}"
        )
        if payload.force_rerun:
            idempotency_key = f"{idempotency_key}:rerun:{uuid4()}"
        token_budget = self.derive_token_budget(plan_code, "obligation_extraction")
        run, created = self.extraction_run_repository.create_or_get(
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_ids=ready_document_ids,
            idempotency_key=idempotency_key,
            token_budget=token_budget,
        )
        if not created:
            if not payload.idempotency_key and run.get("status") in {
                "failed",
                "superseded",
            }:
                replay = self._latest_replayable_extraction_run(
                    business_id=business_id,
                    matter_id=matter_id,
                    tool_slug=tool_slug,
                    document_ids=ready_document_ids,
                    excluded_run_id=run.get("run_id"),
                )
                if replay:
                    return self._extraction_run_response(
                        replay,
                        document_ids=ready_document_ids,
                        skipped_document_ids=skipped_document_ids,
                    )
                retry_key = f"{idempotency_key}:retry:{uuid4()}"
                run, created = self.extraction_run_repository.create_or_get(
                    business_id=business_id,
                    matter_id=matter_id,
                    tool_slug=tool_slug,
                    document_ids=ready_document_ids,
                    idempotency_key=retry_key,
                    token_budget=token_budget,
                )
            else:
                return self._extraction_run_response(
                    run,
                    document_ids=ready_document_ids,
                    skipped_document_ids=skipped_document_ids,
                )
        if not created:
            return self._extraction_run_response(
                run,
                document_ids=ready_document_ids,
                skipped_document_ids=skipped_document_ids,
            )
        ce_payload = {
            "business_id": business_id,
            "user_id": requested_by,
            "domain": "legal",
            "tier": self._ce_tier_for_plan(plan_code),
            "document_ids": ready_document_ids,
            "project_id": (matter.get("linked_project_id") or None),
            "query": self._build_extraction_query(
                matter=matter,
                business_id=business_id,
                document_ids=ready_document_ids,
            ),
            "response_mode": "raw_json",
            "token_budget": token_budget,
            "active_tools": ["legal_order_obligation_extraction"],
            "request_id": run["run_id"],
            "metadata": {
                "operation": "structured_extraction",
                "vertical": "legal",
                "matter_id": matter_id,
            },
        }
        try:
            ce_response = self.context_engine_adapter.extract_structured(
                ce_payload,
                request_id=run["run_id"],
            )
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            completed = (
                self.complete_ai_extraction_run(
                    business_id=business_id,
                    run_id=run["run_id"],
                    status="failed",
                    actual_tokens=None,
                    cost_units=None,
                    candidates_produced=0,
                    candidates_accepted=0,
                    candidates_dismissed=0,
                    degradation_level="full",
                    degraded_reason=str(exc),
                    duration_ms=int((perf_counter() - started_at) * 1000),
                )
                or run
            )
            self.log_extraction_failed(
                business_id=business_id,
                run_id=run["run_id"],
                error=completed.get("degraded_reason") or str(exc),
                degradation_level="full",
            )
            return self._extraction_run_response(
                completed,
                document_ids=ready_document_ids,
                skipped_document_ids=skipped_document_ids,
            )

        # Parse the generic CE response — extract the LLM's structured output
        extraction_data = self._parse_ce_extraction_response(ce_response)
        if extraction_data.get("status") == "failed":
            completed = (
                self.complete_ai_extraction_run(
                    business_id=business_id,
                    run_id=run["run_id"],
                    status="failed",
                    actual_tokens=self._actual_tokens_from_ce_response(ce_response),
                    cost_units=None,
                    candidates_produced=0,
                    candidates_accepted=0,
                    candidates_dismissed=0,
                    degradation_level="full",
                    degraded_reason=extraction_data.get("degraded_reason")
                    or "Structured extraction failed",
                    duration_ms=int((perf_counter() - started_at) * 1000),
                )
                or run
            )
            self.log_extraction_failed(
                business_id=business_id,
                run_id=run["run_id"],
                error=completed.get("degraded_reason")
                or "Structured extraction failed",
                degradation_level="full",
            )
            return LegalObligationExtractionRunResponse(
                run_id=run["run_id"],
                status="failed",
                message=self._extraction_message("failed", 0),
                document_ids=ready_document_ids,
                candidates_produced=0,
                candidates_accepted=0,
                candidates_dismissed=0,
                candidates_downgraded=0,
                candidates_rejected=0,
                degradation_level="full",
                degraded_reason=completed.get("degraded_reason"),
                skipped_document_ids=skipped_document_ids,
            )
        candidates = list(extraction_data.get("candidates") or [])
        coverage = self._source_coverage_from_ce(extraction_data)
        accepted_actions: list[dict[str, Any]] = []
        accepted = downgraded = rejected = 0
        for candidate in candidates:
            normalized = self._normalize_ce_obligation_candidate(
                candidate,
                matter=matter,
                document_ids=ready_document_ids,
                run_id=run["run_id"],
                source_coverage=coverage,
                model_name=ce_response.get("model_name"),
            )
            validation = self.extraction_validator.validate_obligation(
                normalized,
                matter_linked_doc_ids=ready_document_ids,
            )
            if validation.outcome == ValidationOutcome.REJECTED:
                rejected += 1
                continue
            next_candidate = dict(validation.candidate)
            if validation.outcome == ValidationOutcome.DOWNGRADED:
                downgraded += 1
                next_candidate["confidence"] = normalized.get("confidence")
                next_candidate["review_status"] = (
                    LegalObligationReviewStatus.cannot_determine.value
                )
                next_candidate["trust_state"] = "cannot_determine"
                next_candidate["confidence_label"] = (
                    LegalConfidenceLabel.cannot_determine.value
                )
            else:
                accepted += 1
            accepted_actions.append(next_candidate)

        created_actions = self.action_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=None,
            actions=accepted_actions,
        )
        status = (
            "partial"
            if extraction_data.get("degradation_level") == "partial"
            else "completed"
        )
        if extraction_data.get("status") == "partial":
            status = "partial"
        elif extraction_data.get("status") == "failed":
            status = "failed"
        token_usage = ce_response.get("token_usage") or {}
        completed = (
            self.complete_ai_extraction_run(
                business_id=business_id,
                run_id=run["run_id"],
                status=status,
                actual_tokens=(
                    token_usage.get("total") if isinstance(token_usage, dict) else None
                ),
                cost_units=None,
                candidates_produced=len(candidates),
                candidates_accepted=len(created_actions),
                candidates_dismissed=rejected,
                degradation_level=extraction_data.get("degradation_level") or "none",
                degraded_reason=extraction_data.get("degraded_reason"),
                duration_ms=int((perf_counter() - started_at) * 1000),
            )
            or run
        )
        self.log_extraction_validated(
            business_id=business_id,
            run_id=run["run_id"],
            accepted=accepted,
            downgraded=downgraded,
            rejected=rejected,
        )
        final_status = completed.get("status") or status
        if final_status in {"completed", "partial"}:
            self._mark_prior_extraction_replaced(
                business_id=business_id,
                matter_id=matter_id,
                superseded_run_id=run.get("supersedes_run_id"),
            )
        return LegalObligationExtractionRunResponse(
            run_id=run["run_id"],
            status=final_status,
            message=self._extraction_message(final_status, len(candidates)),
            document_ids=ready_document_ids,
            candidates_produced=len(candidates),
            candidates_accepted=len(created_actions),
            candidates_dismissed=rejected,
            candidates_downgraded=downgraded,
            candidates_rejected=rejected,
            degradation_level=completed.get("degradation_level") or "none",
            degraded_reason=completed.get("degraded_reason"),
            skipped_document_ids=skipped_document_ids,
            source_coverage=coverage,
        )

    def create_ai_extraction_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        document_ids: list[str],
        idempotency_key: str,
        token_budget: int,
    ) -> dict[str, Any]:
        if not self.extraction_run_repository:
            raise LegalProviderError(
                code="LEGAL_AI_EXTRACTION_REPOSITORY_NOT_CONFIGURED",
                message="Legal AI extraction is not configured",
                provider="legal",
                status_code=503,
            )
        matter_scope = set(self.get_matter_document_scope(business_id, matter_id))
        out_of_scope = [
            document_id
            for document_id in document_ids
            if document_id not in matter_scope
        ]
        if out_of_scope:
            raise LegalProviderError(
                code="LEGAL_AI_DOCUMENT_SCOPE_VIOLATION",
                message="AI extraction can only use documents linked to this matter",
                provider="legal",
                status_code=400,
            )
        logger.info(
            "Legal AI extraction attempted",
            component="LegalMatterService",
            operation="extraction_attempted",
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_count=len(document_ids),
            token_budget=token_budget,
        )
        run, created = self.extraction_run_repository.create_or_get(
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_ids=document_ids,
            idempotency_key=idempotency_key,
            token_budget=token_budget,
        )
        return run

    def complete_ai_extraction_run(
        self,
        *,
        business_id: str,
        run_id: str,
        status: str,
        actual_tokens: int | None,
        cost_units: int | None,
        candidates_produced: int,
        candidates_accepted: int,
        candidates_dismissed: int,
        degradation_level: str = "none",
        degraded_reason: str | None = None,
        duration_ms: int | None = None,
    ) -> dict[str, Any] | None:
        if not self.extraction_run_repository:
            return None
        run = self.extraction_run_repository.mark_completed(
            business_id=business_id,
            run_id=run_id,
            status=status,
            actual_tokens=actual_tokens,
            cost_units=cost_units,
            candidates_produced=candidates_produced,
            candidates_accepted=candidates_accepted,
            candidates_dismissed=candidates_dismissed,
            degradation_level=degradation_level,
            degraded_reason=degraded_reason,
        )
        logger.info(
            "Legal AI extraction completed",
            component="LegalMatterService",
            operation="extraction_completed",
            business_id=business_id,
            run_id=run_id,
            candidates_produced=candidates_produced,
            actual_tokens=actual_tokens,
            duration_ms=duration_ms,
        )
        return run

    def log_extraction_validated(
        self,
        *,
        business_id: str,
        run_id: str,
        accepted: int,
        downgraded: int,
        rejected: int,
    ) -> None:
        logger.info(
            "Legal AI extraction validated",
            component="LegalMatterService",
            operation="extraction_validated",
            business_id=business_id,
            run_id=run_id,
            accepted=accepted,
            downgraded=downgraded,
            rejected=rejected,
        )

    def log_extraction_failed(
        self,
        *,
        business_id: str,
        run_id: str,
        error: str,
        degradation_level: str,
    ) -> None:
        logger.warning(
            "Legal AI extraction failed",
            component="LegalMatterService",
            operation="extraction_failed",
            business_id=business_id,
            run_id=run_id,
            error=error,
            degradation_level=degradation_level,
        )

    def get_latest_readiness_packet(
        self, business_id: str, matter_id: str
    ) -> dict[str, Any] | None:
        return self.readiness_service.get_latest_packet(business_id, matter_id)

    def get_readiness_packet(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
    ) -> dict[str, Any] | None:
        return self.readiness_service.get_packet(business_id, matter_id, packet_id)

    def submit_readiness_packet_feedback(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
        payload: LegalReadinessPacketFeedbackRequest,
        *,
        feedback_by: str,
    ) -> dict[str, Any] | None:
        """Submit lawyer feedback through the readiness domain service boundary."""
        return self.readiness_service.submit_feedback(
            business_id,
            matter_id,
            packet_id,
            missed_important=payload.missed_important,
            feedback_text=payload.feedback_text,
            feedback_by=feedback_by,
        )

    def get_dashboard_summary(self, business_id: str) -> dict[str, Any]:
        """Return the server-owned morning dashboard summary for Legal."""
        as_of = datetime.now(timezone.utc)
        today = as_of.date()
        matters, total = self.repository.list_for_dashboard(business_id)
        matters = self._with_change_signal_counts(business_id, matters)
        matter_ids = [matter["matter_id"] for matter in matters]
        obligations = self.action_repository.list_by_matters(
            business_id=business_id,
            matter_ids=matter_ids,
        )
        timelines = self.timeline_repository.list_by_matters(
            business_id=business_id,
            matter_ids=matter_ids,
        )
        obligations_by_matter = self._group_by_matter_id(obligations)
        timelines_by_matter = self._group_by_matter_id(timelines)
        matters = [
            {
                **matter,
                "case_lifecycle": build_case_lifecycle_signal(
                    matter,
                    timeline=timelines_by_matter.get(matter["matter_id"], []),
                    obligations=obligations_by_matter.get(matter["matter_id"], []),
                    today=today,
                ).model_dump(mode="json"),
            }
            for matter in matters
        ]
        matters_by_id = {matter["matter_id"]: matter for matter in matters}
        active_matters = [
            matter
            for matter in matters
            if self._dashboard_lifecycle_state(matter) == "active"
        ]
        today_matters = sorted(
            [
                matter
                for matter in active_matters
                if self._parse_date(matter.get("next_date")) == today
            ],
            key=lambda matter: (
                matter.get("court_name") or "",
                matter.get("title") or "",
            ),
        )
        week_end = today + timedelta(days=7)
        this_week_matters = sorted(
            [
                matter
                for matter in active_matters
                if (next_date := self._parse_date(matter.get("next_date")))
                and today < next_date <= week_end
            ],
            key=lambda matter: (
                matter.get("next_date") or "9999-12-31",
                matter.get("title") or "",
            ),
        )
        overdue_obligations = [
            obligation
            for obligation in obligations
            if self._is_dashboard_overdue_obligation(obligation, today=today)
        ]
        overdue_obligations.sort(
            key=lambda obligation: (
                obligation.get("due_date") or "9999-12-31",
                -self._priority_rank(obligation.get("priority")),
                obligation.get("created_at") or "",
            )
        )
        unreviewed_obligations = [
            obligation
            for obligation in obligations
            if self._is_dashboard_unreviewed_obligation(obligation)
        ]
        unreviewed_obligations.sort(
            key=lambda obligation: (
                -self._priority_rank(obligation.get("priority")),
                obligation.get("due_date") or "9999-12-31",
                obligation.get("created_at") or "",
            )
        )
        court_update_matters = sorted(
            [
                matter
                for matter in matters
                if (matter.get("unreviewed_change_signal_count") or 0) > 0
            ],
            key=lambda matter: (
                matter.get("unreviewed_change_signal_count") or 0,
                self._parse_datetime(matter.get("latest_change_signal_at"))
                or datetime.min.replace(tzinfo=timezone.utc),
            ),
            reverse=True,
        )
        summary = LegalDashboardSummaryResponse(
            as_of=as_of,
            matter_count=total,
            summarized_matter_count=len(matters),
            active_matter_count=len(active_matters),
            disposed_needing_action_count=sum(
                1
                for matter in matters
                if self._lifecycle_needs_dashboard_attention(matter)
            ),
            today=[
                self._dashboard_matter_summary(matter, action_label="Prepare")
                for matter in today_matters[:10]
            ],
            this_week=[
                self._dashboard_matter_summary(matter, action_label="Prepare")
                for matter in this_week_matters[:10]
            ],
            overdue_obligations=[
                self._dashboard_obligation_summary(
                    obligation,
                    matter=matters_by_id.get(obligation.get("matter_id") or ""),
                    today=today,
                )
                for obligation in overdue_obligations[:10]
                if matters_by_id.get(obligation.get("matter_id") or "")
            ],
            unreviewed_obligations=[
                self._dashboard_obligation_summary(
                    obligation,
                    matter=matters_by_id.get(obligation.get("matter_id") or ""),
                    today=today,
                )
                for obligation in unreviewed_obligations[:10]
                if matters_by_id.get(obligation.get("matter_id") or "")
            ],
            court_updates=[
                self._dashboard_matter_summary(matter, action_label="Review updates")
                for matter in court_update_matters[:10]
            ],
            overdue_obligation_count=len(overdue_obligations),
            unreviewed_count=len(unreviewed_obligations),
            court_updates_count=sum(
                matter.get("unreviewed_change_signal_count") or 0 for matter in matters
            ),
            coverage_gaps=self._dashboard_coverage_gaps(
                business_id=business_id,
                active_matters=active_matters,
                obligations=obligations,
            ),
            last_activity_at=self._dashboard_last_activity_at(matters, obligations),
        )
        return summary.model_dump(mode="json")

    def list_dashboard_attention(
        self, business_id: str, *, limit: int = 5
    ) -> list[dict[str, Any]]:
        """Return legal matter attention records normalized for the Shell dashboard."""
        summary = self.get_dashboard_summary(business_id)
        alerts: list[dict[str, Any]] = []

        for item in summary.get("overdue_obligations", []):
            alerts.append(
                {
                    "id": f"legal:obligation:{item.get('action_id') or item.get('matter_id')}:overdue",
                    "type": "deadline",
                    "title": "Overdue court direction",
                    "message": (
                        f"{item.get('lawyer_action') or item.get('description')} ({item.get('matter_title')})"
                    ),
                    "actionLabel": "Open matter",
                    "actionRoute": f"/my/business/vertical/legal/matters/{item['matter_id']}",
                    "timestamp": str(
                        item.get("due_date") or summary.get("as_of") or ""
                    ),
                    "icon": "!",
                    "_priority": 0,
                }
            )

        for matter in summary.get("today", []):
            alerts.append(
                {
                    "id": f"legal:matter:{matter['matter_id']}:today",
                    "type": "deadline",
                    "title": "Matter listed today",
                    "message": f"{matter.get('title', 'Matter')} is listed today. Prepare the file before court.",
                    "actionLabel": "Prepare",
                    "actionRoute": f"/my/business/vertical/legal/matters/{matter['matter_id']}",
                    "timestamp": str(
                        matter.get("next_date") or summary.get("as_of") or ""
                    ),
                    "icon": "calendar",
                    "_priority": 5,
                }
            )

        for matter in summary.get("court_updates", []):
            alerts.append(
                {
                    "id": f"legal:matter:{matter['matter_id']}:changes",
                    "type": "info",
                    "title": "Matter has court updates",
                    "message": f"{matter.get('title', 'Matter')} has court updates waiting for review.",
                    "actionLabel": "Review updates",
                    "actionRoute": f"/my/business/vertical/legal/matters/{matter['matter_id']}",
                    "timestamp": str(
                        matter.get("last_synced_at") or summary.get("as_of") or ""
                    ),
                    "icon": "i",
                    "_priority": 20,
                }
            )

        alerts.sort(key=lambda item: (item.pop("_priority", 99), item["timestamp"]))
        return alerts[: max(1, min(limit, 10))]

    def get_source_snapshot(
        self,
        business_id: str,
        matter_id: str,
    ) -> LegalMatterSourceSnapshotResponse:
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )

        snapshot_id = matter.get("import_snapshot_id")
        if not snapshot_id:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="No provider snapshot is linked to this matter",
                provider="legal",
                status_code=404,
            )

        snapshot = self.import_repository.find_by_id(
            business_id, snapshot_id, include_expired=True
        )
        if not snapshot or snapshot.get("matter_id") not in {None, matter_id}:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="The provider snapshot was not found or has expired",
                provider="legal",
                status_code=404,
            )

        expired = self.readiness_service.is_snapshot_expired(snapshot)
        safe_snapshot = {
            **snapshot,
            "raw_snapshot_id": snapshot.get("snapshot_id"),
            "retained_until": snapshot.get("expires_at"),
            "source_refs": self.readiness_service.source_refs_from_snapshot(
                snapshot, matter
            ),
            "raw_payload": (
                None
                if expired
                else self._redact_snapshot_value(snapshot.get("raw_payload"))
            ),
            "normalized_payload": (
                {}
                if expired
                else self._redact_snapshot_value(snapshot.get("normalized_payload"))
                or {}
            ),
        }
        if expired:
            safe_snapshot["warnings"] = [
                *(safe_snapshot.get("warnings") or []),
                {
                    "code": "LEGAL_SOURCE_SNAPSHOT_EXPIRED",
                    "message": "Raw provider payload retention has expired; normalized matter state remains available.",
                    "field": "raw_payload",
                    "trust_state": LegalProviderTrustState.cannot_determine.value,
                },
            ]
        return LegalMatterSourceSnapshotResponse.model_validate(safe_snapshot)

    def _resolve_extraction_document_ids(
        self,
        matter: dict[str, Any],
        requested_document_ids: list[str],
    ) -> list[str]:
        if requested_document_ids:
            return list(dict.fromkeys(requested_document_ids))
        order_document_ids = [
            link.get("document_id")
            for link in matter.get("linked_document_links") or []
            if link.get("document_id")
            and link.get("role") == LegalMatterDocumentRole.order.value
        ]
        return list(dict.fromkeys(order_document_ids))

    def _ready_document_ids_for_extraction(
        self,
        *,
        business_id: str,
        document_ids: list[str],
    ) -> tuple[list[str], list[str]]:
        ready: list[str] = []
        skipped: list[str] = []
        for document_id in document_ids:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                skipped.append(document_id)
                continue
            status = str(document.get("status") or "").lower()
            if status in {"processed", "completed"}:
                ready.append(document_id)
            else:
                skipped.append(document_id)
        return ready, skipped

    def _build_extraction_query(
        self,
        *,
        matter: dict[str, Any],
        business_id: str,
        document_ids: list[str],
    ) -> str:
        """Assemble the extraction query using the vertical prompts module.

        The query provides matter-specific context and extraction rules.
        The system prompt and template structure live in the MCP tool definition.
        CE is vertical-agnostic — it just passes this query through the pipeline.
        """
        from services.verticals.legal.prompts import build_legal_order_extraction_query

        matter_context = self._legal_extraction_context(
            business_id=business_id,
            matter=matter,
            document_ids=document_ids,
        )
        order_metadata = self._order_metadata_for_documents(matter, document_ids)
        return build_legal_order_extraction_query(
            matter_context=matter_context,
            order_metadata=order_metadata,
            document_ids=document_ids,
        )

    def _readiness_base_packet(
        self,
        *,
        business_id: str,
        matter_id: str,
        packet_id: str | None,
        generated_by: str,
    ) -> dict[str, Any]:
        if packet_id:
            packet = self.readiness_service.get_packet(
                business_id, matter_id, packet_id
            )
            if not packet:
                raise LegalProviderError(
                    code="LEGAL_READINESS_PACKET_NOT_FOUND",
                    message="Readiness packet not found",
                    provider="legal",
                    status_code=404,
                )
            return packet
        packet = self.readiness_service.get_latest_packet(business_id, matter_id)
        if packet:
            return packet
        return self.readiness_service.prepare_packet(
            business_id,
            matter_id,
            generated_by=generated_by,
        )

    def _build_readiness_augmentation_query(
        self,
        *,
        matter_context: dict[str, Any],
        document_ids: list[str],
    ) -> str:
        from services.verticals.legal.prompts import (
            build_legal_readiness_augmentation_query,
        )

        return build_legal_readiness_augmentation_query(
            matter_context=matter_context,
            document_ids=document_ids,
        )

    def _readiness_context_stats(
        self, matter_context: dict[str, Any]
    ) -> dict[str, Any]:
        """Return non-sensitive context-size stats for readiness augmentation monitoring."""

        payload = json.dumps(
            matter_context, separators=(",", ":"), sort_keys=True, default=str
        )
        count_keys = [
            "document_ids",
            "timeline_highlights",
            "hearing_notes",
            "verified_obligations",
            "missing_or_untrusted_inputs",
            "linked_documents",
            "change_signals",
            "staleness_warnings",
        ]
        return {
            "payload_bytes": len(payload.encode("utf-8")),
            "counts": {key: len(matter_context.get(key) or []) for key in count_keys},
        }

    def _legal_extraction_context(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        document_ids: list[str],
    ) -> dict[str, Any]:
        matter_id = matter["matter_id"]
        timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        return {
            "matter": {
                "matter_id": matter_id,
                "title": matter.get("title"),
                "court_name": matter.get("court_name"),
                "case_type": matter.get("case_type"),
                "case_number": matter.get("case_number"),
                "cnr_number": matter.get("cnr_number"),
                "linked_project_id": matter.get("linked_project_id"),
                "client_role": matter.get("client_role"),
                "client_name": matter.get("client_name"),
                "opponent_name": matter.get("opponent_name"),
                "petitioners": matter.get("petitioners") or [],
                "respondents": matter.get("respondents") or [],
                "next_date": matter.get("next_date"),
                "limitation_date": matter.get("limitation_date"),
            },
            "document_ids": document_ids,
            "timeline_events": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "next_hearing_date": event.get("next_hearing_date"),
                    "source_type": event.get("source_type"),
                    "source_ref": event.get("source_ref"),
                    "source_order_id": event.get("source_order_id"),
                    "source_order_ids": event.get("source_order_ids") or [],
                    "linked_document_id": event.get("linked_document_id"),
                    "linked_document_ids": event.get("linked_document_ids") or [],
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "note_document_ids": event.get("note_document_ids") or [],
                    "importance": event.get("importance") or "normal",
                    "context_reasons": event.get("context_reasons") or [],
                    "review_state": event.get("review_state"),
                    "trust_state": event.get("trust_state"),
                }
                for event in timeline[-30:]
            ],
            "critical_timeline_events": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "linked_document_ids": event.get("linked_document_ids") or [],
                    "importance": event.get("importance"),
                    "context_reasons": event.get("context_reasons") or [],
                }
                for event in timeline
                if event.get("importance") in {"important", "critical"}
            ][-15:],
            "hearing_notes": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "note_document_ids": event.get("note_document_ids") or [],
                    "linked_document_ids": event.get("linked_document_ids") or [],
                }
                for event in timeline
                if event.get("hearing_note")
                or event.get("source_type") in {"lawyer_note", "user_manual"}
                or event.get("event_type") in {"hearing_outcome", "post_hearing_note"}
            ][-10:],
            "existing_obligations": [
                {
                    "action_id": obligation.get("action_id"),
                    "action_type": obligation.get("action_type"),
                    "description": obligation.get("description"),
                    "responsible_party": obligation.get("responsible_party"),
                    "due_date": obligation.get("due_date"),
                    "review_status": obligation.get("review_status"),
                    "lifecycle_status": obligation.get("lifecycle_status"),
                    "relevance": obligation.get("relevance"),
                    "source_event_id": obligation.get("source_event_id"),
                    "source_order_id": obligation.get("source_order_id"),
                    "source_document_id": obligation.get("source_document_id"),
                    "proof_document_ids": obligation.get("proof_document_ids") or [],
                    "priority": obligation.get("priority"),
                    "trust_state": obligation.get("trust_state"),
                }
                for obligation in obligations[-50:]
            ],
        }

    def _order_metadata_for_documents(
        self,
        matter: dict[str, Any],
        document_ids: list[str],
    ) -> list[dict[str, Any]]:
        matter_id = matter["matter_id"]
        order_actions = self.action_repository.list_order_actions_by_matter(
            business_id=matter["business_id"],
            matter_id=matter_id,
        )
        metadata: list[dict[str, Any]] = []
        for document_id in document_ids:
            action = next(
                (
                    item
                    for item in order_actions
                    if item.get("source_order_document_id") == document_id
                    or item.get("source_document_id") == document_id
                ),
                None,
            )
            metadata.append(
                {
                    "document_id": document_id,
                    "order_id": (action or {}).get("source_order_id"),
                    "source_ref": (action or {}).get("source_ref"),
                    "source_order_pdf_status": (action or {}).get(
                        "source_order_pdf_status"
                    ),
                }
            )
        return metadata

    def _parse_ce_extraction_response(
        self, ce_response: dict[str, Any]
    ) -> dict[str, Any]:
        """Parse the generic CE extraction response into the extraction payload.

        The generic endpoint returns:
          {"status": "completed", "response": "...", "structured_data": {...}, ...}

        The LLM's structured output (with candidates, status, etc.) lives in
        `structured_data` if CE parsed it, or in `response` as raw JSON text.
        """
        if ce_response.get("status") == "failed":
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": ce_response.get("degraded_reason")
                or "Context Engine extraction failed",
            }

        # If CE already parsed structured data, use it directly.
        structured = ce_response.get("structured_data")
        if isinstance(structured, dict) and (
            "candidates" in structured
            or "sections" in structured
            or structured.get("status") == "failed"
        ):
            return structured

        # Fall back only to strict whole-body JSON. Do not extract embedded JSON
        # from narrative text; extraction output must not pass through synthesis.
        response_text = str(ce_response.get("response") or "").strip()
        if not response_text:
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": "Empty CE response",
            }

        try:
            parsed = json.loads(response_text)
        except (TypeError, json.JSONDecodeError):
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": "Invalid JSON in CE response",
            }

        if not isinstance(parsed, dict):
            return {
                "status": "failed",
                "degradation_level": "full",
                "candidates": [],
                "degraded_reason": "CE extraction JSON was not an object",
            }
        return parsed

    def _readiness_augmentation_result_from_ce(
        self,
        *,
        ce_response: dict[str, Any],
        document_ids: list[str],
    ) -> AIReadinessAugmentationResult:
        data = self._parse_ce_extraction_response(ce_response)
        if data.get("status") == "failed":
            return AIReadinessAugmentationResult(
                status="failed",
                degradation_level="full",
                degraded_reason=data.get("degraded_reason")
                or "Readiness augmentation failed",
                degraded_sections=[
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ],
                sections=[],
                token_usage=ce_response.get("token_usage") or {},
                model_name=ce_response.get("model_name"),
            )

        accepted_sections: list[AIReadinessSectionCandidate] = []
        rejected = 0
        downgraded = 0
        for raw_section in data.get("sections") or []:
            if not isinstance(raw_section, dict):
                rejected += 1
                continue
            try:
                candidate = AIReadinessSectionCandidate.model_validate(raw_section)
            except Exception:
                rejected += 1
                continue
            validation = self.extraction_validator.validate_packet_section(
                candidate.model_dump(mode="json"),
                matter_linked_doc_ids=document_ids,
            )
            if validation.outcome == ValidationOutcome.REJECTED:
                rejected += 1
                continue
            if validation.outcome == ValidationOutcome.DOWNGRADED:
                downgraded += 1
                candidate = candidate.model_copy(
                    update={
                        "trust_state": "cannot_determine",
                        "confidence": "cannot_determine",
                        "warnings": [*candidate.warnings, validation.reason],
                    }
                )
            accepted_sections.append(candidate)

        valid_section_keys = {
            "last_order_summary",
            "next_hearing_preparation",
            "missing_untrusted_inputs",
        }
        raw_status = str(data.get("status") or "completed")
        status = (
            raw_status if raw_status in {"completed", "partial", "failed"} else "failed"
        )
        raw_degradation_level = str(
            data.get("degradation_level") or ("full" if status == "failed" else "none")
        )
        degradation_level = (
            raw_degradation_level
            if raw_degradation_level in {"none", "partial", "full"}
            else "full"
        )
        raw_degraded_sections = data.get("degraded_sections") or []
        if not isinstance(raw_degraded_sections, list):
            raw_degraded_sections = []
        degraded_sections = [
            section_key
            for section_key in raw_degraded_sections
            if section_key in valid_section_keys
        ]
        degraded_reason = data.get("degraded_reason")
        if rejected or downgraded:
            degradation_level = "partial" if accepted_sections else "full"
            status = "partial" if accepted_sections else "failed"
            degraded_reason = (
                degraded_reason
                or f"{rejected} rejected and {downgraded} downgraded AI readiness section(s)"
            )
        if not accepted_sections and status != "failed":
            status = "failed"
            degradation_level = "full"
            degraded_reason = (
                degraded_reason or "No valid AI readiness sections were returned"
            )

        return AIReadinessAugmentationResult(
            status=status,
            degradation_level=degradation_level,
            degraded_reason=degraded_reason,
            degraded_sections=degraded_sections
            or (
                []
                if accepted_sections
                else [
                    "last_order_summary",
                    "next_hearing_preparation",
                    "missing_untrusted_inputs",
                ]
            ),
            coverage_estimate=data.get("coverage_estimate"),
            sections=accepted_sections,
            token_usage=ce_response.get("token_usage") or {},
            model_name=ce_response.get("model_name"),
        )

    def _source_coverage_from_ce(
        self, ce_response: dict[str, Any]
    ) -> LegalSourceCoverage:
        raw = ce_response.get("source_coverage") or ce_response
        unreadable = raw.get("pages_unreadable") or []
        if isinstance(unreadable, int):
            unreadable = list(range(1, unreadable + 1))
        pages_analyzed = int(raw.get("pages_analyzed") or 0)
        pages_total = raw.get("pages_total")
        coverage_estimate = raw.get("coverage_estimate")
        if coverage_estimate is None and pages_total:
            try:
                coverage_estimate = pages_analyzed / int(pages_total)
            except (TypeError, ValueError, ZeroDivisionError):
                coverage_estimate = None
        return LegalSourceCoverage(
            pages_analyzed=pages_analyzed,
            pages_total=pages_total,
            pages_unreadable=[
                int(page) for page in unreadable if str(page).strip().isdigit()
            ],
            language_confidence=raw.get("language_confidence"),
            coverage_estimate=coverage_estimate,
        )

    def _normalize_ce_obligation_candidate(
        self,
        candidate: dict[str, Any],
        *,
        matter: dict[str, Any],
        document_ids: list[str],
        run_id: str,
        source_coverage: LegalSourceCoverage,
        model_name: str | None,
    ) -> dict[str, Any]:
        confidence = self._numeric_confidence(candidate.get("confidence"))
        confidence_label = self._confidence_label(confidence)
        source_refs = self._source_refs(candidate)
        source_document_ids = self._source_document_ids(candidate)
        primary_document_id = source_document_ids[0] if source_document_ids else None
        responsible_party = candidate.get("responsible_party")
        mapped_relevance = self._relevance_for_responsible_party(
            responsible_party=responsible_party,
            client_role=matter.get("client_role"),
        )
        llm_relevance = self._normalized_llm_relevance(candidate.get("relevance"))
        if not matter.get("client_role") and llm_relevance in {
            LegalObligationRelevance.our_side.value,
            LegalObligationRelevance.opponent_side.value,
        }:
            llm_relevance = LegalObligationRelevance.unknown.value
        review_status = (
            LegalObligationReviewStatus.cannot_determine.value
            if confidence_label == LegalConfidenceLabel.cannot_determine.value
            else LegalObligationReviewStatus.unreviewed.value
        )
        lawyer_action = self._truncate_text(candidate.get("lawyer_action"), 80)
        urgency_reason = self._truncate_text(candidate.get("urgency_reason"), 300)
        non_compliance_risk = self._truncate_text(
            candidate.get("non_compliance_risk"), 300
        )
        obligation_kind = self._normalized_obligation_kind(
            candidate.get("obligation_kind")
        )
        appears_repeated = self._optional_bool(candidate.get("appears_repeated"))
        likely_already_addressed = self._optional_bool(
            candidate.get("likely_already_addressed")
        )
        is_obligation = self._optional_bool(candidate.get("is_obligation"))
        return {
            "action_type": "court_direction",
            "description": str(candidate.get("description") or "").strip(),
            "lawyer_action": lawyer_action,
            "obligation_kind": obligation_kind,
            "responsible_party": responsible_party,
            "owner_user_id": None,
            "due_date": candidate.get("due_date"),
            "priority": "high" if candidate.get("priority") == "high" else "normal",
            "urgency_reason": urgency_reason,
            "non_compliance_risk": non_compliance_risk,
            "appears_repeated": appears_repeated,
            "likely_already_addressed": likely_already_addressed,
            "is_obligation": is_obligation,
            "status": "needs_review",
            "source_event_id": None,
            "source_order_id": candidate.get("source_order_id"),
            "source_document_id": primary_document_id,
            "source_ref": source_refs[0] if source_refs else None,
            "proof_required": candidate.get("proof_required"),
            "proof_document_ids": [],
            "confidence": confidence,
            "review_status": review_status,
            "lifecycle_status": "open",
            "proof_status": LegalProofStatus.no_proof.value,
            "relevance": (
                llm_relevance
                if mapped_relevance == LegalObligationRelevance.unknown.value
                and llm_relevance
                else mapped_relevance
            ),
            "confidence_label": confidence_label,
            "source_coverage": source_coverage.model_dump(mode="json"),
            "condition": candidate.get("condition"),
            "reasoning_summary": candidate.get("reasoning_summary"),
            "trust_state": (
                "cannot_determine"
                if confidence_label == LegalConfidenceLabel.cannot_determine.value
                else "ai_extracted_needs_review"
            ),
            "client_safe_summary": None,
            "review_metadata": {
                "extraction_run_id": run_id,
                "reasoning_summary": candidate.get("reasoning_summary"),
                "llm_relevance": llm_relevance,
                "advisory": {
                    "urgency_reason": urgency_reason,
                    "non_compliance_risk": non_compliance_risk,
                    "appears_repeated": appears_repeated,
                    "likely_already_addressed": likely_already_addressed,
                    "is_obligation": is_obligation,
                },
            },
            "provenance": {
                "source_type": "ai_extracted",
                "confidence": self._provenance_confidence(confidence_label),
                "source_snapshot_id": None,
                "source_document_ids": source_document_ids,
                "source_refs": source_refs,
                "extraction_run_id": run_id,
                "tool_slug": "legal_order_obligation_extraction",
                "source_model": model_name,
                "prompt_version": "legal_order_obligation_extraction.v1",
                "extracted_at": datetime.now(timezone.utc),
                "metadata": {
                    "condition": candidate.get("condition"),
                    "reasoning_summary": candidate.get("reasoning_summary"),
                    "lawyer_action": lawyer_action,
                    "obligation_kind": obligation_kind,
                    "llm_relevance": llm_relevance,
                    "urgency_reason": urgency_reason,
                    "non_compliance_risk": non_compliance_risk,
                    "appears_repeated": appears_repeated,
                    "likely_already_addressed": likely_already_addressed,
                    "is_obligation": is_obligation,
                    "source_coverage": source_coverage.model_dump(mode="json"),
                },
            },
        }

    def _source_refs(self, candidate: dict[str, Any]) -> list[str]:
        refs = candidate.get("source_refs") or candidate.get("source_ref") or []
        if isinstance(refs, str):
            refs = [refs]
        normalized: list[str] = []
        for ref in refs:
            if isinstance(ref, dict):
                page = ref.get("page") or ref.get("page_number")
                paragraph = ref.get("paragraph") or ref.get("paragraph_ref")
                label = ", ".join(
                    str(part)
                    for part in [f"page {page}" if page else None, paragraph]
                    if part
                )
                if label:
                    normalized.append(label)
                continue
            text = str(ref or "").strip()
            if text:
                normalized.append(text)
        return list(dict.fromkeys(normalized))

    def _source_document_ids(self, candidate: dict[str, Any]) -> list[str]:
        source_ids = (
            candidate.get("source_document_ids")
            or candidate.get("source_document_id")
            or []
        )
        if isinstance(source_ids, str):
            source_ids = [source_ids]
        source_ids = [
            str(document_id).strip()
            for document_id in source_ids
            if str(document_id).strip()
        ]
        return list(dict.fromkeys(source_ids))

    def _numeric_confidence(self, value: Any) -> float:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, min(1.0, numeric))

    def _confidence_label(self, confidence: float) -> str:
        if confidence < 0.6:
            return LegalConfidenceLabel.cannot_determine.value
        if confidence < 0.75:
            return LegalConfidenceLabel.needs_careful_review.value
        return LegalConfidenceLabel.candidate.value

    def _provenance_confidence(self, confidence_label: str) -> str:
        if confidence_label == LegalConfidenceLabel.candidate.value:
            return "high"
        if confidence_label == LegalConfidenceLabel.needs_careful_review.value:
            return "medium"
        return "cannot_determine"

    def _matter_ask_recent_events(
        self, timeline: list[dict[str, Any]]
    ) -> list[dict[str, str | None]]:
        ordered = sorted(
            timeline,
            key=lambda event: (
                str(event.get("event_date") or ""),
                str(event.get("created_at") or ""),
            ),
            reverse=True,
        )
        events: list[dict[str, str | None]] = []
        for event in ordered[:3]:
            summary = self._truncate_text(
                event.get("hearing_note")
                or event.get("description")
                or event.get("business")
                or event.get("title")
                or event.get("event_type"),
                100,
            )
            if not summary:
                continue
            title = self._truncate_text(
                event.get("title") or event.get("event_type"), 32
            )
            events.append(
                {
                    "event_date": event.get("event_date"),
                    "summary": (
                        f"{title}: {summary}" if title and title != summary else summary
                    ),
                }
            )
        return events

    def _matter_ask_verified_obligations(
        self, obligations: list[dict[str, Any]]
    ) -> list[dict[str, str | None]]:
        verified = [
            obligation
            for obligation in obligations
            if obligation.get("review_status") in {"verified", "edited"}
            and obligation.get("is_active", True)
            and obligation.get("lifecycle_status", "open") in {"open", "in_progress"}
        ]
        ordered = sorted(
            verified,
            key=lambda obligation: (
                str(obligation.get("due_date") or "9999-12-31"),
                str(obligation.get("created_at") or ""),
            ),
        )
        results: list[dict[str, str | None]] = []
        for obligation in ordered[:5]:
            text = self._truncate_text(
                obligation.get("lawyer_action") or obligation.get("description"),
                80,
            )
            if not text:
                continue
            due_date = obligation.get("due_date")
            results.append(
                {
                    "summary": f"{text} (due {due_date})" if due_date else text,
                }
            )
        return results

    def _truncate_text(self, value: Any, max_length: int) -> str | None:
        text = str(value or "").strip()
        if not text:
            return None
        if len(text) <= max_length:
            return text
        if max_length <= 3:
            return text[:max_length]
        candidate = text[: max_length - 3].rstrip()
        boundary = candidate.rfind(" ")
        if boundary > 0:
            candidate = candidate[:boundary].rstrip()
        return f"{candidate}..." if candidate else text[:max_length]

    def _optional_bool(self, value: Any) -> bool | None:
        if isinstance(value, bool):
            return value
        if value is None:
            return None
        text = str(value).strip().lower()
        if text in {"true", "yes", "1"}:
            return True
        if text in {"false", "no", "0"}:
            return False
        return None

    def _normalized_llm_relevance(self, value: Any) -> str | None:
        normalized = str(value or "").strip().lower()
        mapping = {
            "our_side": LegalObligationRelevance.our_side.value,
            "ours": LegalObligationRelevance.our_side.value,
            "client": LegalObligationRelevance.our_side.value,
            "opponent_side": LegalObligationRelevance.opponent_side.value,
            "opponent": LegalObligationRelevance.opponent_side.value,
            "both": LegalObligationRelevance.both.value,
            "all": LegalObligationRelevance.both.value,
            "unclear": LegalObligationRelevance.unknown.value,
            "unknown": LegalObligationRelevance.unknown.value,
        }
        return mapping.get(normalized)

    def _normalized_obligation_kind(self, value: Any) -> str | None:
        normalized = str(value or "").strip().lower()
        allowed = {
            "filing",
            "payment",
            "appearance",
            "production",
            "compliance",
            "deposit",
            "costs_payment",
            "other",
        }
        return normalized if normalized in allowed else None

    def _actual_tokens_from_ce_response(
        self, ce_response: dict[str, Any]
    ) -> int | None:
        token_usage = ce_response.get("token_usage") or {}
        if not isinstance(token_usage, dict):
            return None
        try:
            return int(token_usage.get("total") or 0)
        except (TypeError, ValueError):
            return None

    def _latest_replayable_extraction_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        document_ids: list[str],
        excluded_run_id: str | None,
    ) -> dict[str, Any] | None:
        if not self.extraction_run_repository:
            return None
        latest = self.extraction_run_repository.find_latest_for_scope(
            business_id=business_id,
            matter_id=matter_id,
            tool_slug=tool_slug,
            document_ids=document_ids,
        )
        if not latest or latest.get("run_id") == excluded_run_id:
            return None
        if latest.get("status") in {"pending", "completed", "partial"}:
            return latest
        return None

    def _extraction_run_response(
        self,
        run: dict[str, Any],
        *,
        document_ids: list[str],
        skipped_document_ids: list[str],
    ) -> LegalObligationExtractionRunResponse:
        status = run.get("status") or "pending"
        candidates_produced = int(run.get("candidates_produced") or 0)
        return LegalObligationExtractionRunResponse(
            run_id=run["run_id"],
            status=status,
            message=self._extraction_message(status, candidates_produced),
            document_ids=document_ids,
            candidates_produced=candidates_produced,
            candidates_accepted=int(run.get("candidates_accepted") or 0),
            candidates_dismissed=int(run.get("candidates_dismissed") or 0),
            degradation_level=run.get("degradation_level") or "none",
            degraded_reason=run.get("degraded_reason"),
            skipped_document_ids=skipped_document_ids,
        )

    def _extraction_message(self, status: str, candidates_produced: int) -> str:
        if status == "failed":
            return "Extraction failed. The AI service was temporarily unavailable. Try again later."
        if status == "superseded":
            return "A newer extraction run replaced this result."
        if status == "partial":
            return f"{candidates_produced} possible direction(s) found. Some content could not be fully analyzed."
        if candidates_produced == 0:
            return "No directions found in the analyzed source. Review the original order for completeness."
        return (
            f"{candidates_produced} possible direction(s) found. "
            "Review them against the original order before relying on this for hearing preparation."
        )

    def _relevance_for_responsible_party(
        self,
        *,
        responsible_party: Any,
        client_role: Any,
    ) -> str:
        party = str(responsible_party or "").strip().lower()
        role = str(client_role or "").strip().lower()
        if not party:
            return LegalObligationRelevance.unknown.value
        if any(marker in party for marker in ("both", "all parties", "parties")):
            return LegalObligationRelevance.both.value
        role_aliases = self._role_aliases(role)
        if any(alias in party for alias in role_aliases):
            return LegalObligationRelevance.our_side.value
        opponent_aliases = self._opponent_aliases(role)
        if any(alias in party for alias in opponent_aliases):
            return LegalObligationRelevance.opponent_side.value
        return LegalObligationRelevance.unknown.value

    def _role_aliases(self, role: str) -> set[str]:
        aliases = {
            "petitioner": {
                "petitioner",
                "petitioners",
                "applicant",
                "applicants",
                "complainant",
            },
            "respondent": {
                "respondent",
                "respondents",
                "defendant",
                "defendants",
                "accused",
            },
            "appellant": {"appellant", "appellants"},
            "accused": {"accused"},
            "complainant": {"complainant", "complainants"},
            "applicant": {"applicant", "applicants", "petitioner"},
            "defendant": {"defendant", "defendants", "respondent"},
            "claimant": {"claimant", "claimants", "applicant"},
        }
        return aliases.get(role, {role} if role else set())

    def _opponent_aliases(self, role: str) -> set[str]:
        opponent = {
            "petitioner": {
                "respondent",
                "respondents",
                "defendant",
                "defendants",
                "accused",
            },
            "applicant": {"respondent", "respondents", "opposite party"},
            "complainant": {"accused", "respondent", "respondents"},
            "appellant": {"respondent", "respondents"},
            "respondent": {
                "petitioner",
                "petitioners",
                "applicant",
                "applicants",
                "complainant",
            },
            "defendant": {"plaintiff", "plaintiffs", "petitioner", "petitioners"},
            "accused": {"complainant", "state", "prosecution"},
            "claimant": {"respondent", "respondents"},
        }
        return opponent.get(role, set())

    def _proof_status_for_documents(
        self, business_id: str, document_ids: list[str]
    ) -> str:
        if not document_ids:
            return LegalProofStatus.no_proof.value
        for document_id in document_ids:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document or str(document.get("status") or "").lower() not in {
                "processed",
                "completed",
            }:
                return LegalProofStatus.proof_linked_unprocessed.value
        return LegalProofStatus.proof_linked.value

    def _ce_tier_for_plan(self, plan_code: PlanCode | str) -> str:
        value = (
            plan_code.value
            if isinstance(plan_code, PlanCode)
            else str(plan_code or "").lower()
        )
        if value in {"professional", "chambers"}:
            return "pro"
        if value == "enterprise":
            return "enterprise"
        return "free"

    def _validate_links(
        self,
        business_id: str,
        *,
        linked_project_id: str | None,
        linked_document_ids: list[str] | None,
    ) -> None:
        if linked_project_id:
            project = self.project_repository.find_by_id(linked_project_id, business_id)
            if not project:
                raise ValueError("Linked project was not found for this business")

        for document_id in linked_document_ids or []:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                raise ValueError(f"Linked document was not found: {document_id}")

    def _validate_documents_for_matter_link(
        self,
        business_id: str,
        linked_document_ids: list[str],
    ) -> None:
        for document_id in linked_document_ids:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                raise LegalProviderError(
                    code="LEGAL_LINKED_DOCUMENT_NOT_FOUND",
                    message="Linked document was not found for this business",
                    provider="legal",
                    status_code=404,
                )

    def _ensure_matter_exists(self, business_id: str, matter_id: str) -> None:
        self._get_matter_or_raise(business_id, matter_id)

    def _ensure_matter_editable(self, business_id: str, matter_id: str) -> None:
        matter = self._get_matter_or_raise(business_id, matter_id)
        if matter.get("status") == "inactive_over_limit":
            raise LegalProviderError(
                code="LEGAL_MATTER_INACTIVE_OVER_LIMIT",
                message="This matter is read-only because it is inactive under the current plan.",
                provider="legal",
                status_code=403,
            )

    def _get_matter_or_raise(self, business_id: str, matter_id: str) -> dict[str, Any]:
        matter = self.repository.find_by_id(business_id, matter_id)
        if matter:
            return matter
        raise LegalProviderError(
            code="LEGAL_MATTER_NOT_FOUND",
            message="Legal matter not found",
            provider="legal",
            status_code=404,
        )

    def _enrich_matter_for_detail(
        self, business_id: str, matter_id: str
    ) -> dict[str, Any] | None:
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return None
        matter = self._with_change_signal_counts(business_id, [matter])[0]
        return self._with_case_lifecycle_signals(
            business_id, [matter], include_matter_graph=True
        )[0]

    def _matter_alert(
        self,
        matter: dict[str, Any],
        *,
        alert_id: str,
        alert_type: str,
        title: str,
        message: str,
        priority: int,
    ) -> dict[str, Any]:
        return {
            "id": alert_id,
            "type": alert_type,
            "title": title,
            "message": message,
            "actionLabel": "Open matter",
            "actionRoute": f"/my/business/vertical/legal/matters/{matter['matter_id']}",
            "timestamp": str(matter.get("next_date") or matter.get("updated_at") or ""),
            "icon": "!",
            "_priority": priority,
        }

    def _group_by_matter_id(
        self, rows: list[dict[str, Any]]
    ) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            matter_id = str(row.get("matter_id") or "")
            if matter_id:
                grouped.setdefault(matter_id, []).append(row)
        return grouped

    def _dashboard_lifecycle_state(self, matter: dict[str, Any]) -> str:
        lifecycle = (
            matter.get("case_lifecycle")
            if isinstance(matter.get("case_lifecycle"), dict)
            else {}
        )
        state = str(lifecycle.get("state") or "").strip().lower()
        if state:
            return state
        return normalize_court_status(matter.get("status"))

    def _lifecycle_needs_dashboard_attention(self, matter: dict[str, Any]) -> bool:
        lifecycle = (
            matter.get("case_lifecycle")
            if isinstance(matter.get("case_lifecycle"), dict)
            else {}
        )
        state = str(lifecycle.get("state") or "").strip().lower()
        if state in {"abated", "transferred"}:
            return True
        if state != "disposed":
            return False
        return (
            lifecycle.get("deadline_status") == "upcoming"
            or lifecycle.get("urgency") == "critical"
        )

    def _dashboard_matter_summary(
        self,
        matter: dict[str, Any],
        *,
        action_label: str,
    ) -> LegalDashboardMatterSummary:
        lifecycle_state = self._dashboard_lifecycle_state(matter)
        return LegalDashboardMatterSummary(
            matter_id=matter["matter_id"],
            title=matter.get("title") or "Matter",
            court_name=matter.get("court_name"),
            cnr_number=matter.get("cnr_number"),
            next_date=matter.get("next_date"),
            hearing_purpose=self._dashboard_hearing_purpose(matter),
            status=matter.get("status"),
            lifecycle_state=(
                lifecycle_state
                if lifecycle_state
                in {
                    "active",
                    "disposed",
                    "stayed",
                    "abated",
                    "transferred",
                    "unknown",
                }
                else "unknown"
            ),
            action_label=action_label,
            last_synced_at=self._parse_datetime(matter.get("last_synced_at")),
        )

    def _dashboard_hearing_purpose(self, matter: dict[str, Any]) -> str | None:
        lifecycle = (
            matter.get("case_lifecycle")
            if isinstance(matter.get("case_lifecycle"), dict)
            else {}
        )
        next_action = str(lifecycle.get("next_action") or "").strip()
        if (
            not next_action
            or "prepare for the next listed hearing" in next_action.lower()
        ):
            return None
        if len(next_action) > 120:
            return f"{next_action[:117].rstrip()}..."
        return next_action

    def _dashboard_obligation_summary(
        self,
        obligation: dict[str, Any],
        *,
        matter: dict[str, Any] | None,
        today: date,
    ) -> LegalDashboardObligationSummary:
        due_date = self._parse_date(obligation.get("due_date"))
        return LegalDashboardObligationSummary(
            action_id=obligation.get("action_id"),
            matter_id=obligation.get("matter_id") or "",
            matter_title=(matter or {}).get("title") or "Matter",
            description=obligation.get("description") or "Court direction",
            lawyer_action=obligation.get("lawyer_action"),
            due_date=due_date.isoformat() if due_date else None,
            days_overdue=(
                (today - due_date).days if due_date and due_date < today else None
            ),
            priority=obligation.get("priority"),
            relevance=self._dashboard_relevance(obligation),
        )

    def _dashboard_relevance(self, obligation: dict[str, Any]) -> str:
        value = (
            str(obligation.get("relevance") or LegalObligationRelevance.unknown.value)
            .strip()
            .lower()
        )
        if value in {
            LegalObligationRelevance.our_side.value,
            LegalObligationRelevance.opponent_side.value,
            LegalObligationRelevance.both.value,
            LegalObligationRelevance.unknown.value,
        }:
            return value
        return LegalObligationRelevance.unknown.value

    def _is_dashboard_overdue_obligation(
        self, obligation: dict[str, Any], *, today: date
    ) -> bool:
        due_date = self._parse_date(obligation.get("due_date"))
        return bool(
            due_date
            and due_date < today
            and self._is_dashboard_verified_obligation(obligation)
            and self._is_dashboard_open_obligation(obligation)
            and self._is_dashboard_lawyer_relevant(obligation)
        )

    def _is_dashboard_unreviewed_obligation(self, obligation: dict[str, Any]) -> bool:
        review_status = str(
            obligation.get("review_status") or obligation.get("status") or ""
        ).lower()
        return (
            review_status in {"", "needs_review", "unreviewed", "cannot_determine"}
            and self._is_dashboard_open_obligation(obligation)
            and self._is_dashboard_lawyer_relevant(obligation)
        )

    def _is_dashboard_verified_obligation(self, obligation: dict[str, Any]) -> bool:
        review_status = str(
            obligation.get("review_status") or obligation.get("status") or ""
        ).lower()
        return review_status in {
            "accepted",
            "approved",
            "verified",
            "reviewed",
            "edited",
        }

    def _is_dashboard_open_obligation(self, obligation: dict[str, Any]) -> bool:
        return str(obligation.get("lifecycle_status") or "open").lower() in {
            "open",
            "in_progress",
        }

    def _is_dashboard_lawyer_relevant(self, obligation: dict[str, Any]) -> bool:
        return (
            self._dashboard_relevance(obligation)
            != LegalObligationRelevance.opponent_side.value
        )

    def _priority_rank(self, value: Any) -> int:
        priority = str(value or "").lower()
        if priority == "high":
            return 3
        if priority == "medium":
            return 2
        return 1

    def _dashboard_coverage_gaps(
        self,
        *,
        business_id: str,
        active_matters: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
    ) -> LegalDashboardCoverageGaps:
        order_document_ids: list[str] = []
        matters_without_order_pdf = 0
        for matter in active_matters:
            matter_order_ids = [
                link.get("document_id")
                for link in matter.get("linked_document_links") or []
                if link.get("role") == LegalMatterDocumentRole.order.value
                and link.get("document_id")
            ]
            if not matter_order_ids:
                matters_without_order_pdf += 1
            order_document_ids.extend(matter_order_ids)
        documents = {
            document.get("document_id"): document
            for document in self.document_repository.find_by_ids(
                business_id, order_document_ids
            )
        }
        processed_order_pdfs = 0
        for document_id in dict.fromkeys(order_document_ids):
            status = str((documents.get(document_id) or {}).get("status") or "").lower()
            if status in {"processed", "completed"}:
                processed_order_pdfs += 1
        linked_order_pdfs = len(list(dict.fromkeys(order_document_ids)))
        obligations_without_proof = sum(
            1
            for obligation in obligations
            if self._is_dashboard_verified_obligation(obligation)
            and self._is_dashboard_open_obligation(obligation)
            and self._is_dashboard_lawyer_relevant(obligation)
            and obligation.get("proof_required")
            and not obligation.get("proof_document_ids")
        )
        return LegalDashboardCoverageGaps(
            matters_without_order_pdf=matters_without_order_pdf,
            linked_order_pdfs=linked_order_pdfs,
            processed_order_pdfs=processed_order_pdfs,
            unprocessed_order_pdfs=max(linked_order_pdfs - processed_order_pdfs, 0),
            obligations_without_proof=obligations_without_proof,
        )

    def _dashboard_last_activity_at(
        self,
        matters: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
    ) -> datetime | None:
        candidates: list[datetime] = []
        for item in [*matters, *obligations]:
            for field in (
                "latest_change_signal_at",
                "updated_at",
                "last_synced_at",
                "created_at",
            ):
                parsed = self._parse_datetime(item.get(field))
                if parsed:
                    candidates.append(parsed)
        return max(candidates) if candidates else None

    def _parse_date(self, value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not value:
            return None
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    def _parse_datetime(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if isinstance(value, date):
            return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    def _should_update_next_date_from_hearing_note(
        self,
        matter: dict[str, Any],
        payload: LogLegalHearingOutcomeRequest,
    ) -> bool:
        """Prevent old hearing annotations from regressing the current next date."""
        if not payload.next_date:
            return False
        current_next_date = self._parse_date(matter.get("next_date"))
        if not current_next_date:
            return True
        hearing_date = payload.hearing_date
        if current_next_date == hearing_date:
            return True
        return payload.next_date >= current_next_date

    def _court_provider(self) -> LegalCourtDataProvider:
        if not self.court_data_provider:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="Court data provider is not configured",
                provider=LegalProviderSource.ecourts_india.value,
                status_code=503,
            )
        return self.court_data_provider

    def _dump_value(self, value: Any) -> Any:
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")
        if isinstance(value, list):
            return [self._dump_value(item) for item in value]
        if isinstance(value, dict):
            return {key: self._dump_value(item) for key, item in value.items()}
        return value

    def _dump_model(self, value: Any) -> Any:
        return self._dump_value(value)

    def _snapshot_value(self, snapshot: Any, field: str) -> Any:
        if isinstance(snapshot, dict):
            return snapshot.get(field)
        return getattr(snapshot, field, None)

    def _bounded_retry_after(self, value: Any) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return CNR_IMPORT_REFRESH_RETRY_AFTER_SECONDS
        return min(max(parsed, 1), 60)

    def _redact_snapshot_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for key, item in value.items():
                key_lower = str(key).lower()
                if any(secret in key_lower for secret in SNAPSHOT_SECRET_KEY_PARTS):
                    continue
                else:
                    redacted[key] = self._redact_snapshot_value(item)
            return redacted
        if isinstance(value, list):
            return [self._redact_snapshot_value(item) for item in value]
        return value

    def _request_id(self, business_id: str, operation: str = "proof") -> str:
        return f"legal-{operation}-{business_id}-{uuid4()}"

    def _ensure_matter_project(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
    ) -> str | None:
        project_id = matter.get("linked_project_id")
        if project_id:
            return str(project_id)
        if not self.project_service:
            logger.warning(
                "Legal matter project service is unavailable",
                component="LegalMatterService",
                operation="ensure_matter_project",
                business_id=business_id,
                matter_id=matter.get("matter_id"),
            )
            return None

        cnr_number = matter.get("cnr_number")
        if cnr_number:
            existing_matter = self.repository.find_project_by_cnr(
                business_id, cnr_number
            )
            if existing_matter:
                project_id = str(existing_matter["linked_project_id"])
                if self._project_exists(business_id, project_id):
                    updated = self.repository.update(
                        business_id,
                        matter["matter_id"],
                        UpdateLegalMatterRequest(linked_project_id=project_id),
                    )
                    if updated:
                        matter.update(updated)
                    return project_id

        project = self.project_service.create_project(
            business_id=business_id,
            name=self._matter_project_name(matter),
            description="Document home for this legal matter.",
            tags=["legal", "matter", "court-data"],
            is_default=False,
        )
        project_id = str(project["project_id"])
        updated = self.repository.update(
            business_id,
            matter["matter_id"],
            UpdateLegalMatterRequest(linked_project_id=project_id),
        )
        if updated:
            matter.update(updated)
        logger.info(
            "Created legal matter project",
            component="LegalMatterService",
            operation="ensure_matter_project",
            business_id=business_id,
            matter_id=matter.get("matter_id"),
            project_id=project_id,
        )
        return project_id

    def _project_exists(self, business_id: str, project_id: str) -> bool:
        if not self.project_repository or not hasattr(
            self.project_repository, "find_by_id"
        ):
            return True
        return bool(self.project_repository.find_by_id(project_id, business_id))

    def _matter_project_name(self, matter: dict[str, Any]) -> str:
        title = str(matter.get("title") or "Legal matter").strip()
        cnr_number = str(matter.get("cnr_number") or "").strip()
        name = f"{title} — {cnr_number}" if cnr_number else title
        return self._clip(name, 120)

    def _dispatch_order_pdf_downloads_from_snapshot(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        project_id: str | None,
    ) -> None:
        if not project_id:
            return
        snapshot = self.import_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        normalized = self._normalized_payload_from_snapshot(snapshot or {})
        self._dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            orders=normalized.get("orders") or [],
        )

    def _dispatch_order_pdf_downloads(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str | None,
        orders: list[dict[str, Any]],
    ) -> None:
        if not self.order_pdf_service or not project_id or not orders:
            return
        self.order_pdf_service.dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            orders=orders,
        )

    def _record_active_matter_delta(
        self,
        *,
        business_id: str,
        matter_id: str,
        delta: int,
        source: str,
        idempotency_key: str | None = None,
    ) -> None:
        if not self.resource_counter_service:
            return
        self.resource_counter_service.record_delta(
            business_id=business_id,
            resource="active_matters",
            delta=delta,
            source=source,
            idempotency_key=idempotency_key or f"{source}:{matter_id}",
            metadata={"matter_id": matter_id},
        )

    def _record_active_matter_transition(
        self,
        *,
        business_id: str,
        matter_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        source: str,
    ) -> None:
        if not before or not after:
            return
        before_counts = self._counts_against_active_matter_limit(before.get("status"))
        after_counts = self._counts_against_active_matter_limit(after.get("status"))
        if before_counts == after_counts:
            return
        transition_key = f"{before.get('status')}->{after.get('status')}:{after.get('updated_at') or uuid4()}"
        self._record_active_matter_delta(
            business_id=business_id,
            matter_id=matter_id,
            delta=1 if after_counts else -1,
            source=source,
            idempotency_key=f"{source}:{matter_id}:{transition_key}",
        )

    @staticmethod
    def _counts_against_active_matter_limit(status: str | None) -> bool:
        return counts_against_active_matter_limit(status)

    def _supersede_ai_suggested_candidates_from_prior_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        superseded_run_id: str | None,
    ) -> None:
        if not superseded_run_id:
            return
        if not hasattr(self.action_repository, "supersede_ai_suggested_by_run"):
            return
        count = self.action_repository.supersede_ai_suggested_by_run(
            business_id=business_id,
            matter_id=matter_id,
            extraction_run_id=superseded_run_id,
        )
        logger.info(
            "Legal AI prior candidates superseded",
            component="LegalMatterService",
            operation="extraction_superseded_candidates",
            business_id=business_id,
            matter_id=matter_id,
            run_id=superseded_run_id,
            candidates_superseded=count,
        )

    def _mark_prior_extraction_replaced(
        self,
        *,
        business_id: str,
        matter_id: str,
        superseded_run_id: str | None,
    ) -> None:
        if not superseded_run_id:
            return
        if self.extraction_run_repository:
            self.extraction_run_repository.mark_superseded(
                business_id=business_id,
                run_id=superseded_run_id,
            )
        self._supersede_ai_suggested_candidates_from_prior_run(
            business_id=business_id,
            matter_id=matter_id,
            superseded_run_id=superseded_run_id,
        )

    def _with_change_signal_counts(
        self,
        business_id: str,
        matters: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        counts = self.change_signal_repository.unreviewed_counts_by_matter(
            business_id=business_id,
            matter_ids=[matter["matter_id"] for matter in matters],
        )
        enriched = []
        for matter in matters:
            change_summary = counts.get(matter["matter_id"], {})
            if change_summary.get("unreviewed_change_signal_count"):
                reviewable_signals = reviewable_change_signals_for_matter(
                    matter,
                    self.change_signal_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=matter["matter_id"],
                    ),
                )
                unreviewed_signals = [
                    signal
                    for signal in reviewable_signals
                    if signal.get("is_new_since_last_review") is True
                ]
                change_summary = {
                    "unreviewed_change_signal_count": len(unreviewed_signals),
                    "latest_change_signal_at": max(
                        (
                            signal.get("detected_at")
                            for signal in unreviewed_signals
                            if signal.get("detected_at")
                        ),
                        default=None,
                    ),
                }
            enriched.append(
                {
                    **matter,
                    "unreviewed_change_signal_count": change_summary.get(
                        "unreviewed_change_signal_count", 0
                    ),
                    "latest_change_signal_at": change_summary.get(
                        "latest_change_signal_at"
                    ),
                }
            )
        return sorted(
            enriched,
            key=lambda matter: (
                0 if matter.get("unreviewed_change_signal_count", 0) else 1,
                matter.get("next_date") or "9999-12-31",
            ),
        )

    def _with_case_lifecycle_signals(
        self,
        business_id: str,
        matters: list[dict[str, Any]],
        *,
        include_matter_graph: bool,
    ) -> list[dict[str, Any]]:
        enriched: list[dict[str, Any]] = []
        for matter in matters:
            timeline: list[dict[str, Any]] = []
            obligations: list[dict[str, Any]] = []
            if include_matter_graph:
                matter_id = matter.get("matter_id")
                if matter_id:
                    timeline = self.timeline_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=str(matter_id),
                    )
                    obligations = self.action_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=str(matter_id),
                    )
            lifecycle = build_case_lifecycle_signal(
                matter,
                timeline=timeline,
                obligations=obligations,
            )
            enriched.append(
                {
                    **matter,
                    "case_lifecycle": lifecycle.model_dump(mode="json"),
                }
            )
        return enriched

    def _normalized_import_payload(
        self,
        result: dict[str, Any],
        obligations: list[LegalObligationCandidateDraft],
    ) -> dict[str, Any]:
        return {
            "matter": result["matter"].model_dump(mode="json"),
            "timeline_events": [
                self._drop_provider_only_fields(event.model_dump(mode="json"))
                for event in result.get("timeline_events") or []
            ],
            "orders": [
                order.model_dump(mode="json") for order in result.get("orders") or []
            ],
            "obligation_candidates": [
                self._action_doc_from_obligation(obligation)
                for obligation in obligations
            ],
            "change_signals": [
                self._drop_provider_only_fields(signal.model_dump(mode="json"))
                for signal in result.get("change_signals") or []
            ],
        }

    def _normalized_payload_from_snapshot(
        self, snapshot: dict[str, Any]
    ) -> dict[str, Any]:
        """Apply the current normalizer to retained raw provider payloads.

        This keeps stored previews useful after normalization fixes without
        spending another provider call, and prevents stale normalized snapshots
        from becoming the source of truth during confirm/replay.
        """
        raw_payload = snapshot.get("raw_payload")
        normalizer = getattr(
            self.court_data_provider, "normalize_cached_case_detail", None
        )
        if isinstance(raw_payload, dict) and callable(normalizer):
            try:
                result = normalizer(
                    raw_payload,
                    request_kind=str(
                        snapshot.get("request_kind") or "cached_case_detail"
                    ),
                )
                obligations = self._candidate_obligations_for_orders(
                    result.get("orders") or []
                )
                return self._normalized_import_payload(result, obligations)
            except Exception as exc:
                logger.warning(
                    "Stored legal import snapshot re-normalization failed; using stored normalized payload",
                    component="LegalMatterService",
                    operation="renormalize_import_snapshot",
                    business_id=snapshot.get("business_id"),
                    snapshot_id=snapshot.get("snapshot_id"),
                    error=str(exc),
                )
        return snapshot.get("normalized_payload") or {}

    def _candidate_obligations_for_orders(
        self,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalObligationCandidateDraft]:
        candidates: list[LegalObligationCandidateDraft] = []
        for order in orders:
            label = (
                order.order_date
                or order.title
                or order.filename
                or order.order_id
                or "imported order"
            )
            candidates.append(
                LegalObligationCandidateDraft(
                    provider=LegalProviderSource.ecourts_india,
                    description=f"Review imported order record from {label} for possible court directions",
                    source_order_id=order.order_id or order.source_ref,
                    source_order_url=order.order_url,
                    source_order_filename=order.filename,
                    source_order_pdf_status=order.pdf_status,
                    source_order_document_id=order.document_id,
                    source_order_download_attempted_at=order.download_attempted_at,
                    source_order_download_error=order.download_error,
                    source_ref=order.source_ref or order.order_id,
                    proof_required=None,
                    confidence=0.2,
                    review_status="unreviewed",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            )
        return candidates

    def _action_doc_from_obligation(
        self, obligation: LegalObligationCandidateDraft
    ) -> dict[str, Any]:
        return {
            "action_type": "imported_order_review",
            "description": obligation.description,
            "responsible_party": obligation.responsible_party,
            "owner_user_id": None,
            "due_date": obligation.due_date,
            "priority": "normal",
            "status": "needs_review",
            "source_event_id": None,
            "source_order_id": obligation.source_order_id,
            "source_order_url": obligation.source_order_url,
            "source_order_filename": obligation.source_order_filename,
            "source_document_id": obligation.source_order_document_id,
            "source_order_pdf_status": obligation.source_order_pdf_status,
            "source_order_document_id": obligation.source_order_document_id,
            "source_order_download_attempted_at": obligation.source_order_download_attempted_at,
            "source_order_download_error": obligation.source_order_download_error,
            "source_ref": obligation.source_ref,
            "proof_required": obligation.proof_required,
            "proof_document_ids": [],
            "confidence": obligation.confidence,
            "review_status": obligation.review_status,
            "trust_state": (
                obligation.trust_state.value
                if isinstance(obligation.trust_state, LegalProviderTrustState)
                else obligation.trust_state
            ),
            "client_safe_summary": None,
        }

    def _drop_provider_only_fields(self, value: dict[str, Any]) -> dict[str, Any]:
        next_value = dict(value)
        next_value.pop("provider", None)
        next_value.pop("source_warnings", None)
        return next_value

    def _matter_payload_from_import(
        self, draft: LegalMatterImportDraft
    ) -> CreateLegalMatterRequest:
        petitioner = draft.petitioners[0] if draft.petitioners else "Client"
        respondent = draft.respondents[0] if draft.respondents else None
        status = self._matter_status_from_import(draft.status)
        status_stage = status_text_as_proceeding_stage(draft.status)
        court_stage = draft.stage or status_stage
        current_purpose = draft.current_purpose or draft.stage or status_stage
        return CreateLegalMatterRequest(
            title=self._clip(draft.title or self._fallback_title(draft), 240),
            matter_type="litigation",
            status=status,
            court_type=draft.court_type,
            court_name=self._clip(draft.court_name or "Court not available", 240),
            case_type=draft.case_type,
            case_type_full=draft.case_type_full,
            case_number=draft.case_number or draft.registration_number,
            cnr_number=draft.cnr_number,
            filing_number=draft.filing_number,
            registration_number=draft.registration_number,
            court_stage=court_stage,
            current_purpose=current_purpose,
            client_name=self._clip(petitioner, 200),
            client_role="petitioner",
            opponent_name=self._clip(respondent, 200) if respondent else None,
            petitioners=draft.petitioners,
            respondents=draft.respondents,
            advocates=draft.advocates,
            respondent_advocates=draft.respondent_advocates,
            acts_sections=draft.acts_sections,
            next_date=self._safe_date(draft.next_date),
            filing_date=self._safe_date(draft.filing_date),
            registration_date=self._safe_date(draft.registration_date),
            decision_date=self._safe_date(draft.decision_date),
            first_hearing_date=self._safe_date(draft.first_hearing_date),
            last_hearing_date=self._safe_date(draft.last_hearing_date),
            last_business_text=draft.last_business_text,
            provider_data_modified_at=draft.provider_data_modified_at,
            limitation_date=None,
            linked_project_id=None,
            linked_document_ids=[],
            practice_area=draft.case_type,
            notes="Imported from court data. Review all imported fields before relying on them.",
            tags=["imported", "ecourts"],
            case_duration_days=draft.case_duration_days,
            hearing_count=draft.hearing_count,
            order_count=draft.order_count,
            district=draft.district,
            state=draft.state,
            judges=draft.judges,
        )

    def _matter_status_from_import(self, status: str | None) -> str:
        return normalize_court_status(status)

    def _fallback_title(self, draft: LegalMatterImportDraft) -> str:
        if draft.petitioners and draft.respondents:
            return f"{draft.petitioners[0]} vs {draft.respondents[0]}"
        if draft.cnr_number:
            return f"Matter {draft.cnr_number}"
        return "Imported legal matter"

    def _safe_date(self, value: str | None) -> str | None:
        if not value:
            return None
        text = value.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return text
        for date_format in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
            try:
                return datetime.strptime(text, date_format).date().isoformat()
            except ValueError:
                continue
        return None

    def _clip(self, value: str, limit: int) -> str:
        return value[:limit].strip() or value[:limit]
