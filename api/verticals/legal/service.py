"""Business logic for legal matters."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from api.v1.business_mode.enums import PlanCode
from config.settings import Settings
from repositories.document_repository import DocumentRepository
from repositories.project_repository import ProjectRepository
from shared_layer.logging import StructuredLogger

from .adapters.contracts import LegalCourtDataProvider, LegalResearchProvider
from .adapters.exceptions import LegalProviderError
from .models import (
    ConfirmLegalMatterImportRequest,
    CreateLegalMatterRequest,
    EcourtsCnrProofRequest,
    EcourtsSearchProofRequest,
    ImportLegalMatterPreviewRequest,
    IndianKanoonDocumentProofRequest,
    IndianKanoonSearchProofRequest,
    LegalHearingOutcomeResponse,
    LegalCourtOrderDraft,
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalMatterImportConfirmResponse,
    LegalMatterImportDraft,
    LegalMatterImportPreviewResponse,
    LegalMatterImportRefreshResponse,
    LegalMatterSourceSnapshotResponse,
    LegalObligationCandidateDraft,
    LegalProviderWarning,
    LegalProviderSource,
    LegalProviderTrustState,
    LinkLegalObligationProofDocumentsRequest,
    LinkLegalMatterDocumentsRequest,
    LinkLegalTimelineDocumentRequest,
    LogLegalHearingOutcomeRequest,
    ProviderProofResponse,
    ReviewLegalChangeSignalRequest,
    ReviewLegalObligationRequest,
    UpdateLegalMatterRequest,
    is_disposed_court_status,
    normalize_court_status,
)
from .repository import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtImportRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from .readiness_repository import LegalReadinessPacketRepository
from .readiness_service import LegalReadinessService
from .sync_service import LegalMatterSyncService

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

ACTIVE_MATTER_LIMIT_STATUSES = {"active", "stayed"}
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
        settings: Settings,
        court_data_provider: LegalCourtDataProvider | None = None,
        legal_research_provider: LegalResearchProvider | None = None,
        readiness_service: LegalReadinessService | None = None,
        sync_service: LegalMatterSyncService | None = None,
        resource_counter_service: Any | None = None,
        extraction_run_repository: Any | None = None,
        project_service: Any | None = None,
        document_service: Any | None = None,
        order_pdf_service: Any | None = None,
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
        self.legal_research_provider = legal_research_provider
        self.resource_counter_service = resource_counter_service
        self.extraction_run_repository = extraction_run_repository
        self.project_service = project_service
        self.document_service = document_service
        self.order_pdf_service = order_pdf_service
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
    ) -> tuple[list[dict[str, Any]], int]:
        matters, total = self.repository.list(
            business_id,
            status=status,
            query_text=query_text,
            page=page,
            page_size=page_size,
        )
        return self._with_change_signal_counts(business_id, matters), total

    def create_matter(self, business_id: str, payload: CreateLegalMatterRequest) -> dict[str, Any]:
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
        return matter

    def get_matter(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return None
        return self._with_change_signal_counts(business_id, [matter])[0]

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
        return updated_matter

    def archive_matter(self, business_id: str, matter_id: str) -> bool:
        self._ensure_matter_editable(business_id, matter_id)
        current_matter = self.repository.find_by_id(business_id, matter_id)
        deleted = self.repository.soft_delete(business_id, matter_id)
        if not deleted:
            return False

        self.timeline_repository.soft_delete_by_matter(business_id, matter_id)
        self.action_repository.soft_delete_by_matter(business_id, matter_id)
        self.change_signal_repository.soft_delete_by_matter(business_id, matter_id)
        self.import_repository.soft_delete_by_matter(business_id, matter_id)
        self.readiness_repository.soft_delete_by_matter(business_id, matter_id)
        if self._counts_against_active_matter_limit((current_matter or {}).get("status")):
            self._record_active_matter_delta(
                business_id=business_id,
                matter_id=matter_id,
                delta=-1,
                source="vertical_legal_matter_archive",
            )
        return True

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
        return matter

    async def check_for_updates(
        self,
        business_id: str,
        matter_id: str,
    ):
        result = await self.sync_service.check_for_updates(
            business_id=business_id,
            matter_id=matter_id,
            request_id=self._request_id(business_id, "check-updates"),
        )
        snapshot_id = getattr(result, "snapshot_id", None)
        if snapshot_id:
            matter = result.matter.model_dump(mode="json") if hasattr(result.matter, "model_dump") else result.matter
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
        return result

    async def preview_import_from_cnr(
        self,
        business_id: str,
        payload: ImportLegalMatterPreviewRequest,
    ) -> LegalMatterImportPreviewResponse | LegalMatterImportRefreshResponse:
        provider = self._court_provider()
        cnr_number = payload.cnr_number.strip().upper()
        try:
            result = await provider.fetch_case_by_cnr(
                cnr_number,
                request_id=self._request_id(business_id, "import-preview"),
                include_raw=True,
            )
        except LegalProviderError as exc:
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
            warnings=[warning.model_dump(mode="json") for warning in result.get("warnings") or []],
        )
        matter = result["matter"].model_copy(update={"raw_snapshot_id": snapshot["snapshot_id"]})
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
        refresh_result = await provider.request_case_refresh(
            cnr_number,
            request_id=self._request_id(business_id, "import-refresh"),
            include_raw=True,
        )
        snapshot_model = refresh_result.get("snapshot")
        normalized_payload = {
            "status": "refresh_requested",
            "cnr_number": cnr_number,
            "retry_after_seconds": self._bounded_retry_after(refresh_result.get("retry_after_seconds")),
        }
        snapshot = self.import_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_refresh",
            provider_request_id=self._snapshot_value(snapshot_model, "provider_request_id"),
            request_hash=self._snapshot_value(snapshot_model, "request_hash"),
            raw_payload=self._snapshot_value(snapshot_model, "raw_payload"),
            normalized_payload=normalized_payload,
            warnings=[self._dump_model(warning) for warning in refresh_result.get("warnings") or []],
            status="refresh_requested",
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
        existing = self.repository.find_by_import_snapshot(business_id, payload.snapshot_id)
        if existing:
            project_id = self._ensure_matter_project(
                business_id=business_id,
                matter=existing,
            )
            if project_id and existing.get("linked_project_id") != project_id:
                existing = self.repository.find_by_id(business_id, existing["matter_id"]) or existing
            self._dispatch_order_pdf_downloads_from_snapshot(
                business_id=business_id,
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                project_id=project_id or existing.get("linked_project_id"),
            )
            return LegalMatterImportConfirmResponse(
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                matter=existing,
                timeline_count=len(self.timeline_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=existing["matter_id"],
                )),
                obligation_count=len(self.action_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=existing["matter_id"],
                )),
                change_signal_count=len(self.change_signal_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=existing["matter_id"],
                )),
            )

        snapshot = self.import_repository.find_by_id(business_id, payload.snapshot_id)
        if not snapshot:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="The import preview was not found or has expired",
                provider=LegalProviderSource.ecourts_india.value,
                status_code=404,
            )

        normalized = snapshot.get("normalized_payload") or {}
        matter_draft = LegalMatterImportDraft.model_validate(normalized.get("matter") or {})
        matter_payload = payload.matter or self._matter_payload_from_import(matter_draft)
        if matter_payload.cnr_number:
            duplicate = self.repository.find_active_by_cnr(business_id, matter_payload.cnr_number)
            if duplicate:
                return self._confirm_existing_matter_for_snapshot(
                    business_id=business_id,
                    matter=duplicate,
                    snapshot_id=payload.snapshot_id,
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
        self.import_repository.mark_confirmed(business_id, payload.snapshot_id, matter_id)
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
            matter = self.repository.find_by_id(business_id, matter["matter_id"]) or matter
        self.import_repository.mark_confirmed(business_id, snapshot_id, matter["matter_id"])
        self._dispatch_order_pdf_downloads_from_snapshot(
            business_id=business_id,
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            project_id=project_id or matter.get("linked_project_id"),
        )
        return LegalMatterImportConfirmResponse(
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            matter=matter,
            timeline_count=len(self.timeline_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter["matter_id"],
            )),
            obligation_count=len(self.action_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter["matter_id"],
            )),
            change_signal_count=len(self.change_signal_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter["matter_id"],
            )),
        )

    def list_timeline(self, business_id: str, matter_id: str) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.timeline_repository.list_by_matter(business_id=business_id, matter_id=matter_id)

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

    def list_obligations(self, business_id: str, matter_id: str) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.action_repository.list_by_matter(business_id=business_id, matter_id=matter_id)

    def review_obligation(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        payload: ReviewLegalObligationRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_exists(business_id, matter_id)
        action = self.action_repository.review_action(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            review_status=payload.normalized_review_status(),
            reviewed_by=reviewed_by,
            description=payload.description,
            review_note=payload.review_note,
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

    def link_obligation_proof_documents(
        self,
        business_id: str,
        matter_id: str,
        action_id: str,
        payload: LinkLegalObligationProofDocumentsRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        matter = self._get_matter_or_raise(business_id, matter_id)
        linked_document_ids = set(matter.get("linked_document_ids") or [])
        proof_document_ids = payload.proof_document_ids
        missing_links = [
            document_id for document_id in proof_document_ids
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
        obligation = self.action_repository.update_proof_documents(
            business_id=business_id,
            matter_id=matter_id,
            action_id=action_id,
            proof_document_ids=proof_document_ids,
            reviewed_by=reviewed_by,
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
        self._get_matter_or_raise(business_id, matter_id)
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        current = next(
            (obligation for obligation in obligations if obligation.get("action_id") == action_id),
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
        matter = self._get_matter_or_raise(business_id, matter_id)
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
                "source_ref": f"post_hearing:{datetime.now(timezone.utc).isoformat()}",
                "confidence": 1.0,
                "review_status": "verified",
                "trust_state": "user_verified",
                "created_by": created_by,
            },
        )
        obligation_candidates = self.action_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=None,
            actions=[
                {
                    "action_type": "post_hearing_direction",
                    "description": direction,
                    "responsible_party": None,
                    "owner_user_id": None,
                    "due_date": payload.next_date.isoformat() if payload.next_date else None,
                    "priority": "normal",
                    "status": "needs_review",
                    "source_event_id": event.get("event_id"),
                    "source_order_id": None,
                    "source_document_id": None,
                    "source_ref": event.get("source_ref"),
                    "proof_required": "Link proof or filing document when available",
                    "proof_document_ids": [],
                    "confidence": 1.0,
                    "review_status": "unreviewed",
                    "trust_state": "user_verified",
                    "client_safe_summary": None,
                    "review_metadata": {"created_from": "post_hearing_quick_capture"},
                }
                for direction in payload.directions
            ],
        )
        if payload.next_date:
            matter = self.repository.update_next_date_from_hearing_note(
                business_id,
                matter_id,
                next_date=payload.next_date.isoformat(),
            ) or matter
        return LegalHearingOutcomeResponse(
            matter=matter,
            timeline_event=event,
            obligation_candidates=obligation_candidates,
        )

    def list_change_signals(self, business_id: str, matter_id: str) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.change_signal_repository.list_by_matter(business_id=business_id, matter_id=matter_id)

    def review_change_signal(
        self,
        business_id: str,
        matter_id: str,
        change_id: str,
        payload: ReviewLegalChangeSignalRequest,
        *,
        reviewed_by: str,
    ) -> dict[str, Any]:
        self._ensure_matter_exists(business_id, matter_id)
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

    def get_matter_document_scope(self, business_id: str, matter_id: str) -> list[str]:
        """Return exact document IDs CE/MCP may use for this matter-scoped operation."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        return list(matter.get("linked_document_ids") or [])

    def derive_token_budget(self, plan_code: PlanCode | str, action: str) -> int:
        plan_value = plan_code.value if isinstance(plan_code, PlanCode) else str(plan_code or "").lower()
        return LEGAL_AI_TOKEN_BUDGETS.get(
            plan_value,
            LEGAL_AI_TOKEN_BUDGETS[PlanCode.FREE.value],
        ).get(action, 4000)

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
        out_of_scope = [document_id for document_id in document_ids if document_id not in matter_scope]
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
        if created:
            self._supersede_ai_suggested_candidates_from_prior_run(
                business_id=business_id,
                matter_id=matter_id,
                superseded_run_id=run.get("supersedes_run_id"),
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

    def get_latest_readiness_packet(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        return self.readiness_service.get_latest_packet(business_id, matter_id)

    def get_readiness_packet(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
    ) -> dict[str, Any] | None:
        return self.readiness_service.get_packet(business_id, matter_id, packet_id)

    def list_dashboard_attention(self, business_id: str, *, limit: int = 5) -> list[dict[str, Any]]:
        """Return legal matter attention records normalized for the Shell dashboard."""
        matters, _ = self.list_matters(
            business_id,
            status="active",
            query_text=None,
            page=1,
            page_size=50,
        )
        today = datetime.now(timezone.utc).date()
        alerts: list[dict[str, Any]] = []

        for matter in matters:
            next_date = self._parse_date(matter.get("next_date"))
            if next_date:
                days_until = (next_date - today).days
                if days_until < 0:
                    alerts.append(self._matter_alert(
                        matter,
                        alert_id=f"legal:matter:{matter['matter_id']}:overdue",
                        alert_type="warning",
                        title="Overdue matter date",
                        message=f"{matter.get('title', 'Matter')} was listed on {next_date.isoformat()}. Review the next step now.",
                        priority=0,
                    ))
                elif days_until <= 7:
                    alerts.append(self._matter_alert(
                        matter,
                        alert_id=f"legal:matter:{matter['matter_id']}:upcoming",
                        alert_type="deadline",
                        title="Matter date coming up",
                        message=f"{matter.get('title', 'Matter')} is listed on {next_date.isoformat()}. Prepare the file before the hearing.",
                        priority=1 + days_until,
                    ))

            change_count = matter.get("unreviewed_change_signal_count") or 0
            if change_count > 0:
                alerts.append(self._matter_alert(
                    matter,
                    alert_id=f"legal:matter:{matter['matter_id']}:changes",
                    alert_type="info",
                    title="Matter has unreviewed changes",
                    message=f"{matter.get('title', 'Matter')} has {change_count} unreviewed court change signal{'s' if change_count != 1 else ''}.",
                    priority=20,
                ))

        alerts.sort(key=lambda item: (item.pop("_priority", 99), item["timestamp"]))
        return alerts[:max(1, min(limit, 10))]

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

        snapshot = self.import_repository.find_by_id(business_id, snapshot_id, include_expired=True)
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
            "source_refs": self.readiness_service.source_refs_from_snapshot(snapshot, matter),
            "raw_payload": None if expired else self._redact_snapshot_value(snapshot.get("raw_payload")),
            "normalized_payload": {}
            if expired
            else self._redact_snapshot_value(snapshot.get("normalized_payload")) or {},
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

    async def proof_ecourts_case_by_cnr(
        self,
        business_id: str,
        payload: EcourtsCnrProofRequest,
        *,
        include_raw: bool,
    ) -> ProviderProofResponse:
        self._ensure_proof_enabled()
        provider = self._court_provider()
        result = await provider.fetch_case_by_cnr(
            payload.cnr_number,
            request_id=self._request_id(business_id),
            include_raw=self._allow_raw(include_raw),
        )
        return self._proof_response(LegalProviderSource.ecourts_india, result)

    async def proof_ecourts_search(
        self,
        business_id: str,
        payload: EcourtsSearchProofRequest,
        *,
        include_raw: bool,
    ) -> ProviderProofResponse:
        self._ensure_proof_enabled()
        provider = self._court_provider()
        result = await provider.search_cases(
            payload.query,
            request_id=self._request_id(business_id),
            page=payload.page,
            include_raw=self._allow_raw(include_raw),
        )
        return self._proof_response(LegalProviderSource.ecourts_india, result)

    async def proof_indian_kanoon_search(
        self,
        business_id: str,
        payload: IndianKanoonSearchProofRequest,
        *,
        include_raw: bool,
    ) -> ProviderProofResponse:
        self._ensure_proof_enabled()
        provider = self._research_provider()
        result = await provider.search_authorities(
            payload.query,
            request_id=self._request_id(business_id),
            page=payload.page,
            include_raw=self._allow_raw(include_raw),
        )
        return self._proof_response(LegalProviderSource.indian_kanoon, result)

    async def proof_indian_kanoon_document(
        self,
        business_id: str,
        payload: IndianKanoonDocumentProofRequest,
        *,
        include_raw: bool,
    ) -> ProviderProofResponse:
        self._ensure_proof_enabled()
        provider = self._research_provider()
        result = await provider.fetch_authority_document(
            payload.document_id,
            request_id=self._request_id(business_id),
            include_raw=self._allow_raw(include_raw),
        )
        return self._proof_response(LegalProviderSource.indian_kanoon, result)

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

    def _ensure_proof_enabled(self) -> None:
        if not self.settings.is_legal_provider_proof_enabled:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_PROOF_DISABLED",
                message="Legal provider proof endpoints are disabled",
                provider="legal",
                status_code=404,
            )

    def _allow_raw(self, include_raw: bool) -> bool:
        return include_raw and self.settings.is_legal_provider_proof_enabled

    def _court_provider(self) -> LegalCourtDataProvider:
        if not self.court_data_provider:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="Court data provider is not configured",
                provider=LegalProviderSource.ecourts_india.value,
                status_code=503,
            )
        return self.court_data_provider

    def _research_provider(self) -> LegalResearchProvider:
        if not self.legal_research_provider:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="Legal research provider is not configured",
                provider=LegalProviderSource.indian_kanoon.value,
                status_code=503,
            )
        return self.legal_research_provider

    def _proof_response(
        self,
        provider: LegalProviderSource,
        result: dict[str, Any],
    ) -> ProviderProofResponse:
        snapshot = result.get("snapshot")
        normalized = {
            key: self._dump_value(value)
            for key, value in result.items()
            if key not in {"warnings", "snapshot"}
        }
        return ProviderProofResponse(
            provider=provider,
            normalized=normalized,
            warnings=result.get("warnings") or [],
            raw_snapshot=snapshot,
        )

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
            existing_matter = self.repository.find_project_by_cnr(business_id, cnr_number)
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
        if not self.project_repository or not hasattr(self.project_repository, "find_by_id"):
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
        normalized = (snapshot or {}).get("normalized_payload") or {}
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
        transition_key = (
            f"{before.get('status')}->{after.get('status')}:"
            f"{after.get('updated_at') or uuid4()}"
        )
        self._record_active_matter_delta(
            business_id=business_id,
            matter_id=matter_id,
            delta=1 if after_counts else -1,
            source=source,
            idempotency_key=f"{source}:{matter_id}:{transition_key}",
        )

    @staticmethod
    def _counts_against_active_matter_limit(status: str | None) -> bool:
        return str(status or "").strip().lower() in ACTIVE_MATTER_LIMIT_STATUSES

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
            enriched.append({
                **matter,
                "unreviewed_change_signal_count": change_summary.get("unreviewed_change_signal_count", 0),
                "latest_change_signal_at": change_summary.get("latest_change_signal_at"),
            })
        return sorted(
            enriched,
            key=lambda matter: (
                0 if matter.get("unreviewed_change_signal_count", 0) else 1,
                matter.get("next_date") or "9999-12-31",
            ),
        )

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
            "orders": [order.model_dump(mode="json") for order in result.get("orders") or []],
            "obligation_candidates": [
                self._action_doc_from_obligation(obligation)
                for obligation in obligations
            ],
            "change_signals": [
                self._drop_provider_only_fields(signal.model_dump(mode="json"))
                for signal in result.get("change_signals") or []
            ],
        }

    def _candidate_obligations_for_orders(
        self,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalObligationCandidateDraft]:
        candidates: list[LegalObligationCandidateDraft] = []
        for order in orders:
            label = order.order_date or order.title or order.filename or order.order_id or "imported order"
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

    def _action_doc_from_obligation(self, obligation: LegalObligationCandidateDraft) -> dict[str, Any]:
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
            "trust_state": obligation.trust_state.value
            if isinstance(obligation.trust_state, LegalProviderTrustState)
            else obligation.trust_state,
            "client_safe_summary": None,
        }

    def _drop_provider_only_fields(self, value: dict[str, Any]) -> dict[str, Any]:
        next_value = dict(value)
        next_value.pop("provider", None)
        next_value.pop("source_warnings", None)
        return next_value

    def _matter_payload_from_import(self, draft: LegalMatterImportDraft) -> CreateLegalMatterRequest:
        petitioner = draft.petitioners[0] if draft.petitioners else "Client"
        respondent = draft.respondents[0] if draft.respondents else None
        status = self._matter_status_from_import(draft.status)
        return CreateLegalMatterRequest(
            title=self._clip(draft.title or self._fallback_title(draft), 240),
            matter_type="litigation",
            status=status,
            court_type=draft.court_type,
            court_name=self._clip(draft.court_name or "Court not available", 240),
            case_type=draft.case_type,
            case_number=draft.case_number or draft.registration_number,
            cnr_number=draft.cnr_number,
            filing_number=draft.filing_number,
            client_name=self._clip(petitioner, 200),
            client_role="petitioner",
            opponent_name=self._clip(respondent, 200) if respondent else None,
            petitioners=draft.petitioners,
            respondents=draft.respondents,
            next_date=None if status == "disposed" else self._safe_date(draft.next_date),
            filing_date=self._safe_date(draft.filing_date),
            limitation_date=None,
            linked_project_id=None,
            linked_document_ids=[],
            practice_area=draft.case_type,
            notes="Imported from court data. Review all imported fields before relying on them.",
            tags=["imported", "ecourts"],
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
