"""Business logic for legal matters."""

from __future__ import annotations

import re
from time import perf_counter
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from config.settings import Settings
from repositories.document_repository import DocumentRepository
from repositories.project_repository import ProjectRepository

from .adapters.contracts import LegalCourtDataProvider, LegalResearchProvider
from .adapters.exceptions import LegalProviderError
from .models import (
    ConfirmLegalMatterImportRequest,
    CreateLegalMatterRequest,
    EcourtsCnrProofRequest,
    EcourtsOrderTextProofRequest,
    EcourtsSearchProofRequest,
    ImportLegalMatterPreviewRequest,
    IndianKanoonDocumentProofRequest,
    IndianKanoonSearchProofRequest,
    LegalCourtOrderDraft,
    LegalMatterImportConfirmResponse,
    LegalMatterImportDraft,
    LegalMatterImportPreviewResponse,
    LegalMatterSourceSnapshotResponse,
    LegalObligationCandidateDraft,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalReadinessSection,
    LegalSourceType,
    LinkLegalMatterDocumentsRequest,
    ProviderProofResponse,
    ReviewLegalChangeSignalRequest,
    ReviewLegalObligationRequest,
    UpdateLegalMatterRequest,
)
from .repository import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtImportRepository,
    LegalMatterRepository,
    LegalReadinessPacketRepository,
    LegalTimelineRepository,
)

SNAPSHOT_SECRET_KEY_PARTS = (
    "token",
    "authorization",
    "api_key",
    "apikey",
    "password",
    "secret",
    "credential",
)

READINESS_SOURCE_TYPES = {source_type.value for source_type in LegalSourceType}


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
        return self.repository.create(business_id, payload)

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
        values = payload.model_dump(exclude_unset=True)
        self._validate_links(
            business_id,
            linked_project_id=values.get("linked_project_id"),
            linked_document_ids=values.get("linked_document_ids"),
        )
        return self.repository.update(business_id, matter_id, payload)

    def archive_matter(self, business_id: str, matter_id: str) -> bool:
        deleted = self.repository.soft_delete(business_id, matter_id)
        if not deleted:
            return False

        self.timeline_repository.soft_delete_by_matter(business_id, matter_id)
        self.action_repository.soft_delete_by_matter(business_id, matter_id)
        self.change_signal_repository.soft_delete_by_matter(business_id, matter_id)
        self.import_repository.soft_delete_by_matter(business_id, matter_id)
        self.readiness_repository.soft_delete_by_matter(business_id, matter_id)
        return True

    def link_documents(
        self,
        business_id: str,
        matter_id: str,
        payload: LinkLegalMatterDocumentsRequest,
    ) -> dict[str, Any]:
        self._ensure_matter_exists(business_id, matter_id)
        self._validate_documents_for_matter_link(business_id, payload.linked_document_ids)
        matter = self.repository.link_documents(
            business_id,
            matter_id,
            payload.linked_document_ids,
        )
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )
        return matter

    async def preview_import_from_cnr(
        self,
        business_id: str,
        payload: ImportLegalMatterPreviewRequest,
    ) -> LegalMatterImportPreviewResponse:
        provider = self._court_provider()
        result = await provider.fetch_case_by_cnr(
            payload.cnr_number,
            request_id=self._request_id(business_id, "import-preview"),
            include_raw=True,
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

    def confirm_import_from_snapshot(
        self,
        business_id: str,
        payload: ConfirmLegalMatterImportRequest,
    ) -> LegalMatterImportConfirmResponse:
        existing = self.repository.find_by_import_snapshot(business_id, payload.snapshot_id)
        if existing:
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
                raise LegalProviderError(
                    code="LEGAL_IMPORT_DUPLICATE_MATTER",
                    message="A matter with this CNR already exists",
                    provider=LegalProviderSource.ecourts_india.value,
                    status_code=409,
                )

        matter = self.repository.create_from_import(
            business_id,
            matter_payload,
            snapshot_id=payload.snapshot_id,
            provider=snapshot["provider"],
        )
        matter_id = matter["matter_id"]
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
        return LegalMatterImportConfirmResponse(
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            matter=matter,
            timeline_count=len(timeline),
            obligation_count=len(obligations),
            change_signal_count=len(change_signals),
        )

    def list_timeline(self, business_id: str, matter_id: str) -> list[dict[str, Any]]:
        self._ensure_matter_exists(business_id, matter_id)
        return self.timeline_repository.list_by_matter(business_id=business_id, matter_id=matter_id)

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
        return action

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
        started_at = perf_counter()
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )

        timeline = self.timeline_repository.list_by_matter(business_id=business_id, matter_id=matter_id)
        obligations = self.action_repository.list_by_matter(business_id=business_id, matter_id=matter_id)
        change_signals = self.change_signal_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        source_snapshot = self._source_snapshot_for_packet(business_id, matter)
        source_list = self._readiness_source_list(matter, timeline, obligations, change_signals, source_snapshot)
        documents, document_warnings = self._document_readiness_items(business_id, matter)
        warnings = self._readiness_warnings(matter, timeline, obligations, documents, source_snapshot)
        warnings.extend(document_warnings)

        sections = [
            self._matter_facts_section(matter, source_list),
            self._next_hearing_section(matter),
            self._recent_timeline_section(timeline),
            self._open_obligations_section(obligations),
            self._document_readiness_section(documents),
            self._missing_proof_section(matter, obligations, documents),
            self._cannot_determine_section(matter, obligations, source_snapshot),
            self._source_list_section(source_list),
        ]

        now = datetime.now(timezone.utc)
        latency_ms = int((perf_counter() - started_at) * 1000)
        packet = {
            "packet_id": str(uuid4()),
            "business_id": business_id,
            "matter_id": matter_id,
            "generated_at": now,
            "generated_by": generated_by,
            "status": "completed",
            "sections": [section.model_dump(mode="json") for section in sections],
            "source_list": source_list,
            "source_map": source_list,
            "warnings": warnings,
            "linked_document_ids": list(matter.get("linked_document_ids") or []),
            "timeline_event_ids": [event["event_id"] for event in timeline if event.get("event_id")],
            "obligation_ids": [item["action_id"] for item in obligations if item.get("action_id")],
            "change_signal_ids": [item["change_id"] for item in change_signals if item.get("change_id")],
            "ai_sections": "pending_phase_3",
            "model_metadata": {
                "ce_invoked": False,
                "mcp_invoked": False,
                "mode": "bs_deterministic_pre_phase_3",
            },
            "latency_ms": latency_ms,
            "created_at": now,
        }
        return self.readiness_repository.create(packet)

    def get_latest_readiness_packet(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        self._ensure_matter_exists(business_id, matter_id)
        return self.readiness_repository.find_latest(business_id, matter_id)

    def get_readiness_packet(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
    ) -> dict[str, Any] | None:
        self._ensure_matter_exists(business_id, matter_id)
        return self.readiness_repository.find_by_id(business_id, matter_id, packet_id)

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

        expired = self._is_snapshot_expired(snapshot)
        safe_snapshot = {
            **snapshot,
            "raw_snapshot_id": snapshot.get("snapshot_id"),
            "retained_until": snapshot.get("expires_at"),
            "source_refs": self._source_refs_from_snapshot(snapshot, matter),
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

    def _source_snapshot_for_packet(
        self,
        business_id: str,
        matter: dict[str, Any],
    ) -> dict[str, Any] | None:
        snapshot_id = matter.get("import_snapshot_id")
        if not snapshot_id:
            return None
        snapshot = self.import_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        if not snapshot or snapshot.get("matter_id") not in {None, matter.get("matter_id")}:
            return None
        return snapshot

    def _readiness_source_list(
        self,
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        change_signals: list[dict[str, Any]],
        snapshot: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        sources: list[dict[str, Any]] = []
        snapshot_id = matter.get("import_snapshot_id")
        retained_until = snapshot.get("expires_at") if snapshot else None
        provider = matter.get("import_provider") or "ominsights"
        matter_source_type = LegalSourceType.timeline_event.value

        matter_fields = [
            ("matter:title", matter_source_type, "Matter title", matter.get("title")),
            ("matter:court_name", matter_source_type, "Court name", matter.get("court_name")),
            ("matter:status", matter_source_type, "Matter status", matter.get("status")),
            ("matter:next_date", matter_source_type, "Next hearing date", matter.get("next_date")),
            ("matter:cnr_number", matter_source_type, "CNR number", matter.get("cnr_number")),
        ]
        for source_ref, source_type, title, value in matter_fields:
            sources.append(self._source_entry(
                source_ref=source_ref,
                source_type=source_type,
                provider=provider,
                title=title,
                snapshot_id=snapshot_id,
                retained_until=retained_until,
                excerpt=str(value) if value else None,
            ))

        for event in timeline:
            source_ref = event.get("source_ref") or f"timeline:{event.get('event_id')}"
            sources.append(self._source_entry(
                source_ref=source_ref,
                source_type="timeline_event",
                provider=provider,
                title=event.get("title") or event.get("event_type") or "Timeline event",
                snapshot_id=event.get("source_snapshot_id") or snapshot_id,
                retained_until=retained_until,
                excerpt=event.get("description"),
            ))

        for obligation in obligations:
            source_ref = obligation.get("source_ref") or f"obligation:{obligation.get('action_id')}"
            sources.append(self._source_entry(
                source_ref=source_ref,
                source_type="obligation",
                provider=provider,
                title=obligation.get("description") or "Obligation",
                document_id=obligation.get("source_document_id"),
                snapshot_id=obligation.get("source_snapshot_id") or snapshot_id,
                retained_until=retained_until,
                excerpt=obligation.get("proof_required"),
            ))

        for signal in change_signals:
            source_ref = signal.get("source_ref") or f"change_signal:{signal.get('change_id')}"
            sources.append(self._source_entry(
                source_ref=source_ref,
                source_type="timeline_event",
                provider=provider,
                title=signal.get("title") or "Change signal",
                snapshot_id=signal.get("source_snapshot_id") or snapshot_id,
                retained_until=retained_until,
                excerpt=signal.get("description"),
            ))

        seen: set[str] = set()
        unique_sources: list[dict[str, Any]] = []
        for source in sources:
            key = source["source_ref"]
            if key in seen:
                continue
            seen.add(key)
            unique_sources.append(source)
        return unique_sources

    def _source_entry(
        self,
        *,
        source_ref: str,
        source_type: str,
        provider: str,
        title: str,
        document_id: str | None = None,
        snapshot_id: str | None = None,
        retained_until: Any | None = None,
        excerpt: str | None = None,
    ) -> dict[str, Any]:
        if source_type not in READINESS_SOURCE_TYPES:
            raise ValueError(f"Unsupported legal readiness source_type: {source_type}")
        return {
            "source_ref": source_ref,
            "source_type": source_type,
            "provider": provider if provider in {"ecourts_india", "indian_kanoon", "ominsights"} else "ominsights",
            "title": title,
            "document_id": document_id,
            "snapshot_id": snapshot_id,
            "retained_until": retained_until.isoformat() if isinstance(retained_until, datetime) else retained_until,
            "excerpt": excerpt,
        }

    def _matter_facts_section(
        self,
        matter: dict[str, Any],
        source_list: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        source_refs = [
            source["source_ref"]
            for source in source_list
            if source["source_ref"].startswith("matter:")
        ]
        facts = [
            {"label": "Court", "value": matter.get("court_name")},
            {"label": "Parties", "value": self._matter_parties(matter)},
            {"label": "Status", "value": matter.get("status")},
            {"label": "Next date", "value": matter.get("next_date")},
            {"label": "CNR", "value": matter.get("cnr_number")},
        ]
        return LegalReadinessSection(
            section_key="matter_facts",
            title="Matter facts",
            content="Core matter facts assembled by Business Service.",
            items=facts,
            source_refs=source_refs,
            trust_state="provider_verified" if matter.get("import_provider") else "user_verified",
            warnings=[],
        )

    def _next_hearing_section(self, matter: dict[str, Any]) -> LegalReadinessSection:
        next_date = self._parse_date(matter.get("next_date"))
        item: dict[str, Any] = {"date": matter.get("next_date"), "status": "no_date", "days_until": None}
        warnings: list[str] = []
        if next_date:
            days_until = (next_date - datetime.now(timezone.utc).date()).days
            if days_until < 0:
                status = "overdue"
            elif days_until == 0:
                status = "today"
            else:
                status = "upcoming"
            item = {"date": next_date.isoformat(), "status": status, "days_until": days_until}
        else:
            warnings.append("No next hearing date is available.")
        return LegalReadinessSection(
            section_key="next_hearing_status",
            title="Next hearing status",
            content=item["status"],
            items=[item],
            source_refs=["matter:next_date"] if matter.get("next_date") else [],
            trust_state="provider_verified" if matter.get("next_date_source") else "cannot_determine",
            warnings=warnings,
        )

    def _recent_timeline_section(self, timeline: list[dict[str, Any]]) -> LegalReadinessSection:
        recent = sorted(
            timeline,
            key=lambda event: (event.get("event_date") or "", event.get("created_at") or ""),
            reverse=True,
        )[:5]
        return LegalReadinessSection(
            section_key="recent_timeline_changes",
            title="Recent timeline changes",
            content=f"{len(recent)} recent timeline events.",
            items=recent,
            source_refs=[event.get("source_ref") for event in recent if event.get("source_ref")],
            trust_state="provider_verified" if recent else "cannot_determine",
            warnings=[] if recent else ["No timeline events are available."],
        )

    def _open_obligations_section(self, obligations: list[dict[str, Any]]) -> LegalReadinessSection:
        open_items = [
            obligation
            for obligation in obligations
            if (obligation.get("review_status") or "unreviewed") == "unreviewed"
            and obligation.get("is_active", True)
        ]
        return LegalReadinessSection(
            section_key="open_obligations",
            title="Open obligations",
            content=f"{len(open_items)} unreviewed obligations need lawyer review.",
            items=open_items,
            source_refs=[item.get("source_ref") for item in open_items if item.get("source_ref")],
            trust_state="unreviewed" if open_items else "user_verified",
            warnings=[],
        )

    def _document_readiness_section(self, documents: list[dict[str, Any]]) -> LegalReadinessSection:
        return LegalReadinessSection(
            section_key="document_readiness",
            title="Document readiness",
            content=f"{len(documents)} linked documents checked.",
            items=documents,
            source_refs=[
                f"document:{document['document_id']}"
                for document in documents
                if document.get("document_id")
            ],
            trust_state="user_verified" if documents else "cannot_determine",
            warnings=[] if documents else ["No documents are linked to this matter."],
        )

    def _missing_proof_section(
        self,
        matter: dict[str, Any],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        warnings: list[dict[str, Any]] = []
        if not matter.get("cnr_number"):
            warnings.append({"field": "cnr_number", "message": "No CNR is linked to this matter."})
        if not documents:
            warnings.append({"field": "linked_document_ids", "message": "No uploaded documents are linked."})
        for obligation in obligations:
            if obligation.get("proof_required") and not obligation.get("proof_document_ids"):
                warnings.append({
                    "field": "proof_document_ids",
                    "message": obligation.get("proof_required"),
                    "obligation_id": obligation.get("action_id"),
                })
        return LegalReadinessSection(
            section_key="missing_proof_warnings",
            title="Missing proof warnings",
            content=f"{len(warnings)} missing proof warnings.",
            items=warnings,
            source_refs=[],
            trust_state="cannot_determine" if warnings else "user_verified",
            warnings=[],
        )

    def _cannot_determine_section(
        self,
        matter: dict[str, Any],
        obligations: list[dict[str, Any]],
        snapshot: dict[str, Any] | None,
    ) -> LegalReadinessSection:
        warnings: list[dict[str, Any]] = []
        for field in ("court_name", "next_date", "cnr_number"):
            if not matter.get(field):
                warnings.append({"field": field, "message": f"{field} cannot be determined from current matter data."})
        for obligation in obligations:
            if obligation.get("trust_state") == "cannot_determine" or obligation.get("review_status") == "cannot_determine":
                warnings.append({
                    "field": "obligation",
                    "obligation_id": obligation.get("action_id"),
                    "message": obligation.get("description"),
                })
        if snapshot and self._is_snapshot_expired(snapshot):
            warnings.append({"field": "source_snapshot", "message": "Raw source snapshot retention has expired."})
        return LegalReadinessSection(
            section_key="cannot_determine_warnings",
            title="Cannot determine warnings",
            content=f"{len(warnings)} cannot-determine items.",
            items=warnings,
            source_refs=[],
            trust_state="cannot_determine" if warnings else "user_verified",
            warnings=[],
        )

    def _source_list_section(self, source_list: list[dict[str, Any]]) -> LegalReadinessSection:
        return LegalReadinessSection(
            section_key="source_list",
            title="Source list",
            content=f"{len(source_list)} source references.",
            items=source_list,
            source_refs=[source["source_ref"] for source in source_list],
            trust_state="provider_verified" if source_list else "cannot_determine",
            warnings=[],
        )

    def _document_readiness_items(
        self,
        business_id: str,
        matter: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], list[str]]:
        documents: list[dict[str, Any]] = []
        warnings: list[str] = []
        for document_id in matter.get("linked_document_ids") or []:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                documents.append({
                    "document_id": document_id,
                    "filename": None,
                    "status": "missing",
                    "parsed_available": False,
                })
                warnings.append(f"Linked document is no longer available: {document_id}")
                continue
            status = document.get("status") or "unknown"
            documents.append({
                "document_id": document_id,
                "filename": document.get("filename"),
                "status": status,
                "parsed_available": status in {"processed", "completed"},
                "project_id": document.get("project_id"),
            })
        return documents, warnings

    def _readiness_warnings(
        self,
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        snapshot: dict[str, Any] | None,
    ) -> list[str]:
        warnings: list[str] = []
        if not matter.get("next_date"):
            warnings.append("Matter has no next hearing date.")
        if not timeline:
            warnings.append("Matter has no timeline events.")
        if not obligations:
            warnings.append("Matter has no obligation candidates.")
        if not documents:
            warnings.append("Matter has no linked documents.")
        if matter.get("import_snapshot_id") and not snapshot:
            warnings.append("Matter import snapshot metadata could not be read.")
        if snapshot and self._is_snapshot_expired(snapshot):
            warnings.append("Matter source snapshot retention has expired.")
        return warnings

    def _source_refs_from_snapshot(
        self,
        snapshot: dict[str, Any],
        matter: dict[str, Any],
    ) -> list[dict[str, Any]]:
        normalized = snapshot.get("normalized_payload") or {}
        source_refs = self._readiness_source_list(
            matter,
            normalized.get("timeline_events") or [],
            normalized.get("obligation_candidates") or [],
            normalized.get("change_signals") or [],
            snapshot,
        )
        return source_refs

    def _is_snapshot_expired(self, snapshot: dict[str, Any]) -> bool:
        expires_at = snapshot.get("expires_at")
        if not isinstance(expires_at, datetime):
            return False
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= datetime.now(timezone.utc)

    def _matter_parties(self, matter: dict[str, Any]) -> str:
        petitioners = matter.get("petitioners") or []
        respondents = matter.get("respondents") or []
        client = petitioners[0] if petitioners else matter.get("client_name") or "Client"
        opponent = respondents[0] if respondents else matter.get("opponent_name")
        return f"{client} vs {opponent}" if opponent else client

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

    async def proof_ecourts_order_text(
        self,
        business_id: str,
        payload: EcourtsOrderTextProofRequest,
        *,
        include_raw: bool,
    ) -> ProviderProofResponse:
        self._ensure_proof_enabled()
        provider = self._court_provider()
        result = await provider.fetch_order_text(
            payload.cnr_number,
            payload.order_identifier,
            request_id=self._request_id(business_id),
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
        if not self.repository.find_by_id(business_id, matter_id):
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
                    source_order_id=order.order_id,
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
            "source_document_id": None,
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
        return CreateLegalMatterRequest(
            title=self._clip(draft.title or self._fallback_title(draft), 240),
            matter_type="litigation",
            status=self._matter_status_from_import(draft.status),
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
            next_date=self._safe_date(draft.next_date),
            filing_date=self._safe_date(draft.filing_date),
            limitation_date=None,
            linked_project_id=None,
            linked_document_ids=[],
            practice_area=draft.case_type,
            notes="Imported from court data. Review all imported fields before relying on them.",
            tags=["imported", "ecourts"],
        )

    def _matter_status_from_import(self, status: str | None) -> str:
        normalized = (status or "").strip().lower()
        if "disposed" in normalized or "closed" in normalized or "decided" in normalized:
            return "disposed"
        if "stay" in normalized:
            return "stayed"
        return "active"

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
