"""Deterministic legal matter readiness packet assembly."""

from __future__ import annotations

from datetime import date, datetime, timezone
from time import perf_counter
from typing import Any, Callable, TypeVar
from uuid import uuid4

from adapters.verticals.legal.exceptions import LegalProviderError
from models.core.provenance import ContentProvenance
from models.verticals.legal import (
    AIReadinessAugmentationResult,
    AIReadinessSectionCandidate,
    LegalReadinessSection,
    LegalSourceType,
    MatterReadinessContext,
    ReviewState,
    normalize_court_status,
)
from repositories.document_repository import DocumentRepository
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
from services.verticals.legal.policies.case_lifecycle import build_case_lifecycle_signal
from services.verticals.legal.policies.change_signal_policy import (
    reviewable_change_signals_for_matter,
)
from services.verticals.legal.policies.court_practitioner_signals import (
    court_signal_text,
    has_compliance_signal,
    has_exparte_signal,
    has_part_heard_signal,
    has_reopened_or_set_aside_signal,
    has_reserved_signal,
    has_sine_die_signal,
)

READINESS_SOURCE_TYPES = {source_type.value for source_type in LegalSourceType}
AI_READINESS_SECTION_KEYS = {
    "last_order_summary",
    "next_hearing_preparation",
    "missing_untrusted_inputs",
}
T = TypeVar("T")


class LegalReadinessService:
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

    def prepare_packet(
        self,
        business_id: str,
        matter_id: str,
        *,
        generated_by: str,
        degradation_level: str = "none",
        degraded_sections: list[str] | None = None,
        degraded_reason: str | None = None,
        ai_sections_included: bool = False,
    ) -> dict[str, Any]:
        started_at = perf_counter()
        step_trace: list[dict[str, Any]] = []
        matter = self._trace_step(
            step_trace,
            "matter_load",
            lambda: self._get_matter_or_raise(business_id, matter_id),
        )

        timeline = self._trace_step(
            step_trace,
            "timeline_assembly",
            lambda: self.timeline_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            ),
        )
        obligations = self._trace_step(
            step_trace,
            "obligation_assembly",
            lambda: self.action_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            ),
        )
        change_signals = self._trace_step(
            step_trace,
            "change_signal_assembly",
            lambda: reviewable_change_signals_for_matter(
                matter,
                self.change_signal_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter_id,
                ),
            ),
        )
        documents, document_warnings = self._trace_step(
            step_trace,
            "document_readiness_assembly",
            lambda: self._document_readiness_items(business_id, matter),
        )
        source_coverage = self._trace_step(
            step_trace,
            "source_coverage_assembly",
            lambda: self._source_coverage_summary(timeline, obligations, documents),
        )
        source_snapshot = self._trace_step(
            step_trace,
            "source_snapshot_lookup",
            lambda: self._source_snapshot_for_packet(business_id, matter),
        )
        source_list = self._trace_step(
            step_trace,
            "source_map_assembly",
            lambda: self._readiness_source_list(
                matter,
                timeline,
                obligations,
                change_signals,
                documents,
                source_snapshot,
            ),
        )
        warnings = self._trace_step(
            step_trace,
            "warning_assembly",
            lambda: self._readiness_warnings(
                matter,
                timeline,
                obligations,
                documents,
                source_snapshot,
                source_coverage,
            ),
        )
        warnings.extend(document_warnings)

        sections = self._trace_step(
            step_trace,
            "section_assembly",
            lambda: [
                self._with_section_provenance(
                    self._matter_facts_section(matter, source_list), source_list
                ),
                self._with_section_provenance(
                    self._court_sync_section(matter, change_signals), source_list
                ),
                self._with_section_provenance(
                    self._next_hearing_section(matter), source_list
                ),
                self._with_section_provenance(
                    self._recent_timeline_section(timeline), source_list
                ),
                self._with_section_provenance(
                    self._hearing_notes_section(timeline), source_list
                ),
                self._with_section_provenance(
                    self._open_obligations_section(obligations), source_list
                ),
                self._with_section_provenance(
                    self._unanalyzed_sources_section(source_coverage, documents),
                    source_list,
                ),
                self._with_section_provenance(
                    self._document_readiness_section(documents), source_list
                ),
                self._with_section_provenance(
                    self._document_roles_section(documents), source_list
                ),
                self._with_section_provenance(
                    self._proof_link_status_section(obligations, documents), source_list
                ),
                self._with_section_provenance(
                    self._missing_proof_section(matter, obligations, documents),
                    source_list,
                ),
                self._with_section_provenance(
                    self._cannot_determine_section(
                        matter, obligations, source_snapshot
                    ),
                    source_list,
                ),
                self._with_section_provenance(
                    self._source_list_section(source_list), source_list
                ),
            ],
        )

        now = datetime.now(timezone.utc)
        latency_ms = int((perf_counter() - started_at) * 1000)
        step_trace.append(
            {
                "step": "deterministic_packet_complete",
                "duration_ms": latency_ms,
                "status": "ok",
            }
        )
        degraded_sections = list(degraded_sections or [])
        if degradation_level not in {"none", "partial", "full"}:
            raise ValueError("Unsupported legal readiness degradation level")
        if degradation_level == "none":
            degraded_sections = []
            degraded_reason = None
        elif not degraded_sections:
            degraded_sections = ["ai_enhancement"]
        if degraded_reason and degraded_reason not in warnings:
            warnings.append(degraded_reason)

        packet = {
            "packet_id": str(uuid4()),
            "business_id": business_id,
            "matter_id": matter_id,
            "generated_at": now,
            "generated_by": generated_by,
            "status": "partial" if degradation_level == "full" else "completed",
            "sections": [section.model_dump(mode="json") for section in sections],
            "source_list": source_list,
            "source_map": source_list,
            "warnings": warnings,
            "staleness_warnings": self._staleness_warnings(matter),
            "coverage_summary": source_coverage["summary"],
            "source_coverage": source_coverage,
            "missed_important_feedback": {
                "prompt": "Did we miss anything important?",
                "response": None,
                "captured_at": None,
            },
            "linked_document_ids": list(matter.get("linked_document_ids") or []),
            "timeline_event_ids": [
                event["event_id"] for event in timeline if event.get("event_id")
            ],
            "obligation_ids": [
                item["action_id"] for item in obligations if item.get("action_id")
            ],
            "change_signal_ids": [
                item["change_id"] for item in change_signals if item.get("change_id")
            ],
            "ai_sections": "included" if ai_sections_included else "not_included",
            "step_trace": step_trace,
            "degradation_level": degradation_level,
            "degraded_sections": degraded_sections,
            "degraded_reason": degraded_reason,
            "ai_sections_included": ai_sections_included,
            "model_metadata": {
                "ce_invoked": False,
                "mcp_invoked": False,
                "mode": "bs_deterministic_pre_phase_3",
                "ai_sections_included": ai_sections_included,
                "degradation_level": degradation_level,
                "degraded_reason": degraded_reason,
                "source_coverage": source_coverage,
            },
            "latency_ms": latency_ms,
            "created_at": now,
        }
        return self.readiness_repository.create(packet)

    def prepare_readiness_packet_with_ai(
        self,
        business_id: str,
        matter_id: str,
        *,
        generated_by: str,
        ce_available: bool = True,
    ) -> dict[str, Any]:
        """Generate a packet while keeping deterministic fallback as the baseline."""

        if not ce_available:
            return self.prepare_packet(
                business_id,
                matter_id,
                generated_by=generated_by,
                degradation_level="full",
                degraded_sections=["ai_enhancement"],
                degraded_reason="AI enhancement unavailable",
                ai_sections_included=False,
            )
        return self.prepare_packet(
            business_id,
            matter_id,
            generated_by=generated_by,
        )

    def get_latest_packet(
        self, business_id: str, matter_id: str
    ) -> dict[str, Any] | None:
        self._ensure_matter_exists(business_id, matter_id)
        return self.readiness_repository.find_latest(business_id, matter_id)

    def get_packet(
        self, business_id: str, matter_id: str, packet_id: str
    ) -> dict[str, Any] | None:
        self._ensure_matter_exists(business_id, matter_id)
        return self.readiness_repository.find_by_id(business_id, matter_id, packet_id)

    def submit_feedback(
        self,
        business_id: str,
        matter_id: str,
        packet_id: str,
        *,
        missed_important: bool,
        feedback_text: str | None,
        feedback_by: str,
    ) -> dict[str, Any] | None:
        """Persist lawyer feedback for a readiness packet after validating matter ownership."""
        self._ensure_matter_exists(business_id, matter_id)
        return self.readiness_repository.update_feedback(
            business_id,
            matter_id,
            packet_id,
            missed_important=missed_important,
            feedback_text=feedback_text,
            feedback_by=feedback_by,
        )

    def source_refs_from_snapshot(
        self,
        snapshot: dict[str, Any],
        matter: dict[str, Any],
    ) -> list[dict[str, Any]]:
        normalized = snapshot.get("normalized_payload") or {}
        return self._readiness_source_list(
            matter,
            normalized.get("timeline_events") or [],
            normalized.get("obligation_candidates") or [],
            normalized.get("change_signals") or [],
            [],
            snapshot,
        )

    def build_matter_readiness_context(
        self,
        business_id: str,
        matter_id: str,
    ) -> MatterReadinessContext:
        """Build the bounded matter memory CE may receive for readiness augmentation."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        change_signals = reviewable_change_signals_for_matter(
            matter,
            self.change_signal_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            ),
        )
        documents, document_warnings = self._document_readiness_items(
            business_id, matter
        )
        source_coverage = self._source_coverage_summary(
            timeline, obligations, documents
        )
        staleness_warnings = self._staleness_warnings(matter)
        lifecycle = build_case_lifecycle_signal(
            matter,
            timeline=timeline,
            obligations=obligations,
        )
        missing_inputs = self._missing_or_untrusted_context_items(
            matter=matter,
            obligations=obligations,
            documents=documents,
            document_warnings=document_warnings,
            staleness_warnings=staleness_warnings,
        )

        return MatterReadinessContext.model_validate(
            {
                "matter": {
                    "matter_id": matter.get("matter_id"),
                    "title": matter.get("title"),
                    "court_name": matter.get("court_name"),
                    "case_type": matter.get("case_type"),
                    "case_number": matter.get("case_number"),
                    "cnr_number": matter.get("cnr_number"),
                    "client_role": matter.get("client_role"),
                    "client_name": matter.get("client_name"),
                    "opponent_name": matter.get("opponent_name"),
                    "next_date": matter.get("next_date"),
                    "limitation_date": matter.get("limitation_date"),
                    "sync_status": matter.get("sync_status"),
                    "last_synced_at": matter.get("last_synced_at"),
                    "case_lifecycle": lifecycle.model_dump(mode="json"),
                },
                "document_ids": list(matter.get("linked_document_ids") or []),
                "timeline_highlights": self._timeline_highlights_for_context(timeline),
                "hearing_notes": [
                    self._hearing_note_readiness_item(event)
                    for event in self._recent_hearing_note_events(timeline)
                ],
                "verified_obligations": self._verified_obligations_for_context(
                    obligations
                ),
                "missing_or_untrusted_inputs": missing_inputs,
                "linked_documents": documents,
                "change_signals": self._change_signals_for_context(change_signals),
                "source_coverage": source_coverage,
                "staleness_warnings": staleness_warnings,
            }
        )

    def create_augmented_packet(
        self,
        base_packet: dict[str, Any],
        result: AIReadinessAugmentationResult,
        *,
        generated_by: str,
        run_id: str,
        model_name: str | None,
    ) -> dict[str, Any]:
        """Create a new packet version with AI sections merged after deterministic sections."""

        now = datetime.now(timezone.utc)
        ai_sections = [
            self._ai_section_from_candidate(
                section, run_id=run_id, model_name=model_name, now=now
            )
            for section in result.sections
        ]
        deterministic_sections = [
            section
            for section in base_packet.get("sections") or []
            if section.get("section_key") not in AI_READINESS_SECTION_KEYS
        ]
        warnings = list(
            dict.fromkeys(
                [
                    *(base_packet.get("warnings") or []),
                    *(
                        section_warning
                        for section in ai_sections
                        for section_warning in section.warnings
                    ),
                ]
            )
        )
        if result.degraded_reason and result.degraded_reason not in warnings:
            warnings.append(result.degraded_reason)
        step_trace = list(base_packet.get("step_trace") or [])
        step_trace.append(
            {
                "step": "ai_readiness_augmentation",
                "duration_ms": int((result.token_usage or {}).get("latency_ms") or 0),
                "status": "failed" if result.status == "failed" else "ok",
            }
        )
        model_metadata = dict(base_packet.get("model_metadata") or {})
        model_metadata.update(
            {
                "ce_invoked": True,
                "mcp_invoked": True,
                "mode": "readiness_augmentation_v1",
                "ai_sections_included": bool(ai_sections),
                "degradation_level": result.degradation_level,
                "degraded_reason": result.degraded_reason,
                "tool_slug": "legal_readiness_augmentation",
                "source_model": model_name,
                "token_usage": result.token_usage,
                "coverage_estimate": result.coverage_estimate,
            }
        )

        packet = {
            **base_packet,
            "packet_id": str(uuid4()),
            "generated_at": now,
            "generated_by": generated_by,
            "status": (
                "partial"
                if result.degradation_level in {"partial", "full"}
                else "completed"
            ),
            "sections": [
                *deterministic_sections,
                *[section.model_dump(mode="json") for section in ai_sections],
            ],
            "warnings": warnings,
            "ai_sections": "included" if ai_sections else "degraded",
            "step_trace": step_trace,
            "degradation_level": result.degradation_level,
            "degraded_sections": list(result.degraded_sections or []),
            "degraded_reason": result.degraded_reason,
            "ai_sections_included": bool(ai_sections),
            "model_metadata": model_metadata,
            "latency_ms": int(base_packet.get("latency_ms") or 0),
            "created_at": now,
        }
        return self.readiness_repository.create(packet)

    def is_snapshot_expired(self, snapshot: dict[str, Any]) -> bool:
        expires_at = snapshot.get("expires_at")
        if not isinstance(expires_at, datetime):
            return False
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= datetime.now(timezone.utc)

    def _trace_step(
        self,
        step_trace: list[dict[str, Any]],
        step: str,
        operation: Callable[[], T],
    ) -> T:
        started_at = perf_counter()
        status = "ok"
        try:
            return operation()
        except Exception:
            status = "failed"
            raise
        finally:
            step_trace.append(
                {
                    "step": step,
                    "duration_ms": int((perf_counter() - started_at) * 1000),
                    "status": status,
                }
            )

    def _with_section_provenance(
        self,
        section: LegalReadinessSection,
        source_list: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        sources_by_ref = {
            source.get("source_ref"): source
            for source in source_list
            if source.get("source_ref")
        }
        section_sources = [
            sources_by_ref[source_ref]
            for source_ref in section.source_refs
            if source_ref in sources_by_ref
        ]
        source_type = (
            "provider_import"
            if any(
                source.get("provider") in {"ecourts_india", "indian_kanoon"}
                for source in section_sources
            )
            else "user_manual"
        )
        confidence = (
            "cannot_determine" if section.trust_state == "cannot_determine" else None
        )
        snapshot_ids = [
            source.get("snapshot_id")
            for source in section_sources
            if source.get("snapshot_id")
        ]
        document_ids = [
            source.get("document_id")
            for source in section_sources
            if source.get("document_id")
        ]
        return section.model_copy(
            update={
                "provenance": ContentProvenance(
                    source_type=source_type,
                    confidence=confidence,
                    source_snapshot_id=snapshot_ids[0] if snapshot_ids else None,
                    source_document_ids=list(dict.fromkeys(document_ids)) or None,
                    source_refs=list(dict.fromkeys(section.source_refs)) or None,
                    extraction_run_id=None,
                    tool_slug=None,
                    source_model=None,
                    prompt_version=None,
                    extracted_at=None,
                    metadata={"section_key": section.section_key},
                ),
            }
        )

    def _get_matter_or_raise(self, business_id: str, matter_id: str) -> dict[str, Any]:
        matter = self.matter_repository.find_by_id(business_id, matter_id)
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )
        return matter

    def _ensure_matter_exists(self, business_id: str, matter_id: str) -> None:
        self._get_matter_or_raise(business_id, matter_id)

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
        if not snapshot or snapshot.get("matter_id") not in {
            None,
            matter.get("matter_id"),
        }:
            return None
        return snapshot

    def _readiness_source_list(
        self,
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        change_signals: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        snapshot: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        sources: list[dict[str, Any]] = []
        snapshot_id = matter.get("import_snapshot_id")
        retained_until = snapshot.get("expires_at") if snapshot else None
        provider = matter.get("import_provider") or "ominsights"
        matter_source_type = LegalSourceType.matter_field.value

        matter_fields = [
            ("matter:title", matter_source_type, "Matter title", matter.get("title")),
            (
                "matter:court_name",
                matter_source_type,
                "Court name",
                matter.get("court_name"),
            ),
            (
                "matter:status",
                matter_source_type,
                "Matter status",
                matter.get("status"),
            ),
            (
                "matter:next_date",
                matter_source_type,
                "Next hearing date",
                matter.get("next_date"),
            ),
            (
                "matter:cnr_number",
                matter_source_type,
                "CNR number",
                matter.get("cnr_number"),
            ),
        ]
        for source_ref, source_type, title, value in matter_fields:
            if not value:
                continue
            sources.append(
                self._source_entry(
                    source_ref=source_ref,
                    source_type=source_type,
                    provider=provider,
                    title=title,
                    snapshot_id=snapshot_id,
                    retained_until=retained_until,
                    excerpt=str(value) if value else None,
                )
            )

        for event in timeline:
            source_ref = event.get("source_ref") or f"timeline:{event.get('event_id')}"
            sources.append(
                self._source_entry(
                    source_ref=source_ref,
                    source_type="timeline_event",
                    provider=provider,
                    title=event.get("title")
                    or event.get("event_type")
                    or "Timeline event",
                    snapshot_id=event.get("source_snapshot_id") or snapshot_id,
                    retained_until=retained_until,
                    excerpt=event.get("description"),
                )
            )

        for obligation in obligations:
            source_ref = (
                obligation.get("source_ref")
                or f"obligation:{obligation.get('action_id')}"
            )
            sources.append(
                self._source_entry(
                    source_ref=source_ref,
                    source_type="obligation",
                    provider=provider,
                    title=obligation.get("description") or "Obligation",
                    document_id=obligation.get("source_document_id"),
                    snapshot_id=obligation.get("source_snapshot_id") or snapshot_id,
                    retained_until=retained_until,
                    excerpt=obligation.get("proof_required"),
                )
            )

        for document in documents:
            document_id = document.get("document_id")
            if not document_id:
                continue
            sources.append(
                self._source_entry(
                    source_ref=f"document:{document_id}",
                    source_type="uploaded_document",
                    provider="ominsights",
                    title=document.get("filename") or "Linked document",
                    document_id=document_id,
                    excerpt=document.get("role"),
                )
            )

        for signal in change_signals:
            source_ref = (
                signal.get("source_ref") or f"change_signal:{signal.get('change_id')}"
            )
            sources.append(
                self._source_entry(
                    source_ref=source_ref,
                    source_type=LegalSourceType.change_signal.value,
                    provider=provider,
                    title=signal.get("title") or "Change signal",
                    snapshot_id=signal.get("source_snapshot_id") or snapshot_id,
                    retained_until=retained_until,
                    excerpt=signal.get("description"),
                )
            )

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
            "provider": (
                provider
                if provider in {"ecourts_india", "indian_kanoon", "ominsights"}
                else "ominsights"
            ),
            "title": title,
            "document_id": document_id,
            "snapshot_id": snapshot_id,
            "retained_until": (
                retained_until.isoformat()
                if isinstance(retained_until, datetime)
                else retained_until
            ),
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
            trust_state=(
                "provider_verified"
                if matter.get("import_provider")
                else "user_verified"
            ),
            warnings=[],
        )

    def _next_hearing_section(self, matter: dict[str, Any]) -> LegalReadinessSection:
        next_date = self._parse_date(matter.get("next_date"))
        item: dict[str, Any] = {
            "date": matter.get("next_date"),
            "status": "no_date",
            "days_until": None,
        }
        warnings: list[str] = []
        if next_date:
            days_until = (next_date - datetime.now(timezone.utc).date()).days
            if days_until < 0:
                status = "overdue"
            elif days_until == 0:
                status = "today"
            else:
                status = "upcoming"
            item = {
                "date": next_date.isoformat(),
                "status": status,
                "days_until": days_until,
            }
        else:
            warnings.append("No next hearing date is available.")
        return LegalReadinessSection(
            section_key="next_hearing_status",
            title="Next hearing status",
            content=item["status"],
            items=[item],
            source_refs=["matter:next_date"] if matter.get("next_date") else [],
            trust_state=(
                "provider_verified"
                if matter.get("next_date_source")
                else "cannot_determine"
            ),
            warnings=warnings,
        )

    def _court_sync_section(
        self,
        matter: dict[str, Any],
        change_signals: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        unreviewed = [
            signal
            for signal in change_signals
            if signal.get("is_new_since_last_review")
        ]
        status = matter.get("sync_status") or "not_checked"
        last_checked = matter.get("last_synced_at")
        warnings: list[str] = []
        if not last_checked:
            warnings.append("Court data has not been checked after matter creation.")
        if status in {"refresh_failed", "provider_unavailable"}:
            warnings.append("Last court-data check failed.")
        if status == "no_cnr":
            warnings.append("Court sync is unavailable until a CNR is linked.")
        if unreviewed:
            warnings.append(
                "Review court change signals before relying on packet facts."
            )
        return LegalReadinessSection(
            section_key="court_sync_status",
            title="Court sync status",
            content=f"{status} with {len(unreviewed)} unreviewed change signal(s).",
            items=[
                {
                    "last_checked_at": last_checked,
                    "sync_status": status,
                    "unreviewed_change_signals": len(unreviewed),
                    "last_refresh_snapshot_id": matter.get("last_refresh_snapshot_id"),
                }
            ],
            source_refs=(
                self._change_signal_source_refs(unreviewed)
                or (["matter:cnr_number"] if matter.get("cnr_number") else [])
            ),
            trust_state=(
                "unreviewed"
                if unreviewed
                else "provider_verified" if last_checked else "cannot_determine"
            ),
            warnings=warnings,
        )

    def _recent_timeline_section(
        self, timeline: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        recent = sorted(
            timeline,
            key=lambda event: (
                event.get("event_date") or "",
                event.get("created_at") or "",
            ),
            reverse=True,
        )[:5]
        return LegalReadinessSection(
            section_key="recent_timeline_changes",
            title="Recent timeline changes",
            content=f"{len(recent)} recent timeline events.",
            items=[
                {
                    "date": event.get("event_date") or "-",
                    "event": event.get("title") or "-",
                }
                for event in recent
            ],
            source_refs=[self._timeline_source_ref(event) for event in recent],
            trust_state="provider_verified" if recent else "cannot_determine",
            warnings=[] if recent else ["No timeline events are available."],
        )

    def _open_obligations_section(
        self, obligations: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        needs_review = [
            obligation
            for obligation in obligations
            if (obligation.get("review_status") or "unreviewed")
            in {"unreviewed", "cannot_determine"}
            and obligation.get("is_active", True)
        ]
        verified_open = [
            obligation
            for obligation in obligations
            if (obligation.get("review_status") or "") in {"verified", "edited"}
            and (obligation.get("lifecycle_status") or "open")
            in {"open", "in_progress"}
            and (obligation.get("relevance") or "unknown")
            in {"our_side", "both", "unknown"}
            and obligation.get("is_active", True)
        ]
        open_items = verified_open + needs_review
        return LegalReadinessSection(
            section_key="open_obligations",
            title="Open obligations",
            content=(
                f"{len(verified_open)} verified obligation(s) are active. "
                f"{len(needs_review)} suggested obligation(s) need lawyer review."
            ),
            items=[
                {
                    "description": item.get("description") or "-",
                    "due_date": item.get("due_date") or "-",
                    "party": item.get("responsible_party") or "-",
                    "review_status": item.get("review_status") or "-",
                    "lifecycle_status": item.get("lifecycle_status") or "-",
                }
                for item in open_items
            ],
            source_refs=[self._obligation_source_ref(item) for item in open_items],
            trust_state="unreviewed" if needs_review else "user_verified",
            warnings=(
                []
                if not needs_review
                else ["AI-suggested obligations are not trusted facts until reviewed."]
            ),
        )

    def _document_readiness_section(
        self, documents: list[dict[str, Any]]
    ) -> LegalReadinessSection:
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

    def _unanalyzed_sources_section(
        self,
        source_coverage: dict[str, Any],
        documents: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        items: list[dict[str, Any]] = []
        for document in documents:
            if document.get("role") == "order" and not document.get("parsed_available"):
                items.append(
                    {
                        "kind": "order_pdf_not_analyzed",
                        "message": "Order PDF is linked but not yet analyzed by File Processing.",
                        "document_id": document.get("document_id"),
                        "filename": document.get("filename"),
                        "status": document.get("status"),
                        "source_ref": f"document:{document.get('document_id')}",
                    }
                )
        if source_coverage.get("orders_missing_pdf"):
            items.append(
                {
                    "kind": "orders_missing_pdf",
                    "message": f"{source_coverage['orders_missing_pdf']} court order(s) have no linked PDF.",
                    "count": source_coverage["orders_missing_pdf"],
                    "source_ref": "matter:source_coverage",
                }
            )
        if source_coverage.get("latest_hearing_missing_source"):
            items.append(
                {
                    "kind": "latest_hearing_missing_source",
                    "message": "Latest material hearing has no linked order or lawyer note.",
                    "source_ref": "matter:latest_hearing",
                }
            )
        return LegalReadinessSection(
            section_key="unanalyzed_sources",
            title="Unanalyzed sources",
            content=(
                f"{len(items)} source gap(s) may limit readiness. Review original court records for completeness."
                if items
                else "No unanalyzed order sources were detected in the linked matter documents."
            ),
            items=items,
            source_refs=[
                str(item.get("source_ref")) for item in items if item.get("source_ref")
            ],
            trust_state="cannot_determine" if items else "user_verified",
            warnings=(
                []
                if not items
                else [
                    "Document coverage is incomplete; do not treat extracted obligations as exhaustive."
                ]
            ),
        )

    def _document_roles_section(
        self, documents: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        role_counts: dict[str, int] = {}
        for document in documents:
            role = document.get("role") or "other"
            role_counts[role] = role_counts.get(role, 0) + 1
        items = [
            {"role": role, "count": count}
            for role, count in sorted(role_counts.items())
        ]
        return LegalReadinessSection(
            section_key="document_roles",
            title="Document roles",
            content=f"{len(items)} document role group(s) available.",
            items=items,
            source_refs=[
                f"document:{document['document_id']}"
                for document in documents
                if document.get("document_id")
            ],
            trust_state="user_verified" if documents else "cannot_determine",
            warnings=[] if documents else ["No document roles are available."],
        )

    def _proof_link_status_section(
        self,
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        linked_document_ids = {document.get("document_id") for document in documents}
        items: list[dict[str, Any]] = []
        for obligation in obligations:
            proof_ids = [
                document_id
                for document_id in obligation.get("proof_document_ids") or []
                if document_id in linked_document_ids
            ]
            if proof_ids:
                status = "proof_linked"
            elif obligation.get("review_status") in {"verified", "edited"}:
                status = "reviewed_no_proof"
            else:
                status = "unreviewed"
            items.append(
                {
                    "obligation_id": obligation.get("action_id"),
                    "status": status,
                    "has_proof": bool(proof_ids),
                    "proof_document_ids": proof_ids,
                    "description": obligation.get("description"),
                    "source_ref": obligation.get("source_ref")
                    or f"obligation:{obligation.get('action_id')}",
                }
            )
        no_proof = [item for item in items if item["status"] != "proof_linked"]
        return LegalReadinessSection(
            section_key="proof_link_status",
            title="Proof link status",
            content=f"{len(no_proof)} obligation(s) still need proof review.",
            items=items,
            source_refs=[
                item.get("source_ref") or f"document:{document_id}"
                for item in items
                for document_id in (item.get("proof_document_ids") or [None])
                if item.get("source_ref") or document_id
            ],
            trust_state="cannot_determine" if no_proof else "user_verified",
            warnings=(
                []
                if not no_proof
                else ["Some obligations have no linked proof document."]
            ),
        )

    def _missing_proof_section(
        self,
        matter: dict[str, Any],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        warnings: list[dict[str, Any]] = []
        if not matter.get("cnr_number"):
            warnings.append(
                {
                    "field": "cnr_number",
                    "message": "No CNR is linked to this matter.",
                }
            )
        if not documents:
            warnings.append(
                {
                    "field": "linked_document_ids",
                    "message": "No uploaded documents are linked.",
                }
            )
        for obligation in obligations:
            if obligation.get("proof_required") and not obligation.get(
                "proof_document_ids"
            ):
                warnings.append(
                    {
                        "field": "proof_document_ids",
                        "message": obligation.get("proof_required"),
                        "obligation_id": obligation.get("action_id"),
                        "source_ref": obligation.get("source_ref")
                        or f"obligation:{obligation.get('action_id')}",
                    }
                )
        return LegalReadinessSection(
            section_key="missing_proof_warnings",
            title="Missing proof warnings",
            content=f"{len(warnings)} missing proof warnings.",
            items=warnings,
            source_refs=[
                warning["source_ref"]
                for warning in warnings
                if warning.get("source_ref")
            ],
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
                warnings.append(
                    {
                        "field": field,
                        "message": f"{field} cannot be determined from current matter data.",
                    }
                )
        for obligation in obligations:
            if (
                obligation.get("trust_state") == "cannot_determine"
                or obligation.get("review_status") == "cannot_determine"
            ):
                warnings.append(
                    {
                        "field": "obligation",
                        "obligation_id": obligation.get("action_id"),
                        "message": obligation.get("description"),
                        "source_ref": obligation.get("source_ref")
                        or f"obligation:{obligation.get('action_id')}",
                    }
                )
        if snapshot and self.is_snapshot_expired(snapshot):
            warnings.append(
                {
                    "field": "source_snapshot",
                    "message": "Raw source snapshot retention has expired.",
                    "source_ref": "matter:title",
                }
            )
        return LegalReadinessSection(
            section_key="cannot_determine_warnings",
            title="Cannot determine warnings",
            content=f"{len(warnings)} cannot-determine items.",
            items=warnings,
            source_refs=[
                warning["source_ref"]
                for warning in warnings
                if warning.get("source_ref")
            ],
            trust_state="cannot_determine" if warnings else "user_verified",
            warnings=[],
        )

    def _hearing_notes_section(
        self, timeline: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        recent = self._recent_hearing_note_events(timeline)
        return LegalReadinessSection(
            section_key="post_hearing_notes",
            title="Post-hearing notes",
            content=f"{len(recent)} lawyer-captured hearing note(s).",
            items=[self._hearing_note_readiness_item(event) for event in recent],
            source_refs=[self._timeline_source_ref(event) for event in recent],
            trust_state="user_verified" if recent else "cannot_determine",
            warnings=[] if recent else ["No post-hearing notes have been captured."],
        )

    def _hearing_note_readiness_item(self, event: dict[str, Any]) -> dict[str, Any]:
        """Shape hearing notes for packet display without leaking internal row fields."""
        item = {
            "event_date": event.get("event_date"),
            "title": event.get("title") or event.get("event_type") or "Hearing",
            "description": event.get("description"),
            "hearing_note": event.get("hearing_note") or event.get("description"),
            "note_directions": event.get("note_directions") or [],
            "note_document_ids": event.get("note_document_ids") or [],
            "linked_document_ids": event.get("linked_document_ids") or [],
            "source_ref": self._timeline_source_ref(event),
        }
        return {
            key: value for key, value in item.items() if value not in (None, "", [])
        }

    def _recent_hearing_note_events(
        self, timeline: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        notes = [
            event
            for event in timeline
            if event.get("hearing_note")
            or event.get("event_type") in {"post_hearing_note", "hearing_outcome"}
        ]
        return sorted(
            notes,
            key=lambda event: (
                event.get("event_date") or "",
                event.get("created_at") or "",
            ),
            reverse=True,
        )[:3]

    def _timeline_highlights_for_context(
        self, timeline: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        newest_first = sorted(
            timeline,
            key=lambda event: (
                str(event.get("event_date") or ""),
                str(event.get("created_at") or ""),
            ),
            reverse=True,
        )
        highlights: list[dict[str, Any]] = []

        def event_key(event: dict[str, Any]) -> str:
            return str(event.get("event_id") or self._timeline_source_ref(event))

        seen: set[str] = set()

        def append_group(events: list[dict[str, Any]], *, group_limit: int) -> None:
            added = 0
            for event in events:
                if added >= group_limit or len(highlights) >= 5:
                    return
                key = event_key(event)
                if key in seen:
                    continue
                seen.add(key)
                added += 1
                highlights.append(self._timeline_highlight_item(event))

        with_human_context = [
            event
            for event in newest_first
            if event.get("hearing_note") or event.get("note_directions")
        ]
        critical = [
            event
            for event in newest_first
            if str(event.get("importance") or "normal") == "critical"
        ]
        important = [
            event
            for event in newest_first
            if str(event.get("importance") or "normal") == "important"
        ]
        append_group(with_human_context, group_limit=2)
        append_group(critical, group_limit=3)
        append_group(important, group_limit=3)
        append_group(newest_first, group_limit=5)
        return highlights

    def _timeline_highlight_item(self, event: dict[str, Any]) -> dict[str, Any]:
        return {
            "event_id": event.get("event_id"),
            "event_date": event.get("event_date"),
            "title": event.get("title") or event.get("event_type"),
            "description": event.get("description"),
            "business_text": event.get("business_text"),
            "court_officer": event.get("court_officer"),
            "next_purpose": event.get("next_purpose"),
            "next_hearing_date": event.get("next_hearing_date"),
            "hearing_note": event.get("hearing_note"),
            "note_directions": event.get("note_directions") or [],
            "linked_document_ids": event.get("linked_document_ids") or [],
            "importance": event.get("importance") or "normal",
            "context_reasons": event.get("context_reasons") or [],
            "source_ref": self._timeline_source_ref(event),
        }

    def _verified_obligations_for_context(
        self, obligations: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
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
        return [
            {
                "action_id": obligation.get("action_id"),
                "description": obligation.get("description"),
                "responsible_party": obligation.get("responsible_party"),
                "due_date": obligation.get("due_date"),
                "priority": obligation.get("priority"),
                "review_status": obligation.get("review_status"),
                "lifecycle_status": obligation.get("lifecycle_status"),
                "proof_status": obligation.get("proof_status"),
                "proof_document_ids": obligation.get("proof_document_ids") or [],
                "source_ref": obligation.get("source_ref")
                or f"obligation:{obligation.get('action_id')}",
            }
            for obligation in ordered[:15]
        ]

    def _missing_or_untrusted_context_items(
        self,
        *,
        matter: dict[str, Any],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        document_warnings: list[str],
        staleness_warnings: list[str],
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for warning in document_warnings + staleness_warnings:
            items.append(
                {
                    "kind": "warning",
                    "message": warning,
                    "source_ref": "matter:cnr_number",
                }
            )
        for document in documents:
            if document.get("role") == "order" and not document.get("parsed_available"):
                items.append(
                    {
                        "kind": "order_pdf_not_ready",
                        "message": "Order PDF is linked but not ready for AI analysis.",
                        "document_id": document.get("document_id"),
                        "filename": document.get("filename"),
                        "source_ref": f"document:{document.get('document_id')}",
                    }
                )
        for obligation in obligations:
            if (
                obligation.get("review_status") in {"verified", "edited"}
                and obligation.get("proof_required")
                and not obligation.get("proof_document_ids")
            ):
                items.append(
                    {
                        "kind": "proof_missing",
                        "message": obligation.get("proof_required"),
                        "obligation_id": obligation.get("action_id"),
                        "source_ref": obligation.get("source_ref")
                        or f"obligation:{obligation.get('action_id')}",
                    }
                )
            if (
                obligation.get("trust_state") == "cannot_determine"
                or obligation.get("review_status") == "cannot_determine"
            ):
                items.append(
                    {
                        "kind": "cannot_determine_obligation",
                        "message": obligation.get("description"),
                        "obligation_id": obligation.get("action_id"),
                        "source_ref": obligation.get("source_ref")
                        or f"obligation:{obligation.get('action_id')}",
                    }
                )
        if matter.get("cnr_number") and not matter.get("last_synced_at"):
            items.append(
                {
                    "kind": "court_sync_missing",
                    "message": "Court data has not been refreshed after import.",
                    "source_ref": "matter:cnr_number",
                }
            )
        return self._dedupe_context_items(items)[:10]

    def _change_signals_for_context(
        self, change_signals: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        unreviewed = [
            signal
            for signal in change_signals
            if signal.get("is_new_since_last_review")
        ]
        ordered = sorted(
            unreviewed,
            key=lambda signal: str(
                signal.get("detected_at") or signal.get("created_at") or ""
            ),
            reverse=True,
        )
        return [
            {
                "change_id": signal.get("change_id"),
                "change_kind": signal.get("change_kind"),
                "title": signal.get("title"),
                "description": signal.get("description"),
                "detected_at": signal.get("detected_at"),
                "source_ref": signal.get("source_ref")
                or f"change_signal:{signal.get('change_id')}",
                "trust_state": signal.get("trust_state"),
            }
            for signal in ordered[:10]
        ]

    def _dedupe_context_items(
        self, items: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        seen: set[tuple[str, str]] = set()
        deduped: list[dict[str, Any]] = []
        for item in items:
            key = (
                str(item.get("kind") or ""),
                str(item.get("source_ref") or item.get("message") or ""),
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        return deduped

    def _ai_section_from_candidate(
        self,
        candidate: AIReadinessSectionCandidate,
        *,
        run_id: str,
        model_name: str | None,
        now: datetime,
    ) -> LegalReadinessSection:
        warnings = list(candidate.warnings)
        warnings.extend(
            [f"Cannot determine: {item}" for item in candidate.cannot_determine]
        )
        warnings.extend([f"Assumption: {item}" for item in candidate.assumptions])
        return LegalReadinessSection(
            section_key=candidate.section_key,
            title=candidate.title,
            content=candidate.content,
            items=candidate.items,
            source_refs=list(dict.fromkeys(candidate.source_refs)),
            trust_state=candidate.trust_state,
            review_state=ReviewState.AI_SUGGESTED,
            provenance=ContentProvenance(
                source_type="ai_enhanced",
                confidence=candidate.confidence,
                source_snapshot_id=None,
                source_document_ids=list(dict.fromkeys(candidate.source_document_ids))
                or None,
                source_refs=list(dict.fromkeys(candidate.source_refs)) or None,
                extraction_run_id=run_id,
                tool_slug="legal_readiness_augmentation",
                source_model=model_name,
                prompt_version="legal_readiness_augmentation.v1",
                extracted_at=now,
                metadata={
                    "section_key": candidate.section_key,
                    "assumptions": candidate.assumptions,
                    "cannot_determine": candidate.cannot_determine,
                },
            ),
            warnings=list(dict.fromkeys(warnings)),
        )

    def _source_list_section(
        self, source_list: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        has_provider_source = any(
            source.get("provider") in {"ecourts_india", "indian_kanoon"}
            for source in source_list
        )
        trust_state = (
            "provider_verified"
            if has_provider_source
            else "user_verified" if source_list else "cannot_determine"
        )
        return LegalReadinessSection(
            section_key="source_list",
            title="Source list",
            content=f"{len(source_list)} source references.",
            items=source_list,
            source_refs=[source["source_ref"] for source in source_list],
            trust_state=trust_state,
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
            role = self._document_role(matter, document_id)
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                documents.append(
                    {
                        "document_id": document_id,
                        "filename": None,
                        "role": role,
                        "role_label": self._document_role_label(role),
                        "status": "missing",
                        "parsed_available": False,
                    }
                )
                warnings.append(
                    f"Linked document is no longer available: {document_id}"
                )
                continue
            status = document.get("status") or "unknown"
            documents.append(
                {
                    "document_id": document_id,
                    "filename": document.get("filename"),
                    "role": role,
                    "role_label": self._document_role_label(role),
                    "status": status,
                    "parsed_available": status in {"processed", "completed"},
                    "project_id": document.get("project_id"),
                }
            )
        return documents, warnings

    def _document_role(self, matter: dict[str, Any], document_id: str) -> str:
        for link in matter.get("linked_document_links") or []:
            if link.get("document_id") == document_id:
                return link.get("role") or "other"
        return "other"

    def _document_role_label(self, role: str) -> str:
        return {
            "pleading": "Pleading",
            "order": "Order",
            "evidence": "Evidence",
            "correspondence": "Correspondence",
            "note": "Note",
            "other": "Other",
        }.get(role, "Other")

    def _staleness_warnings(self, matter: dict[str, Any]) -> list[str]:
        if not matter.get("cnr_number"):
            return []
        last_checked = self._parse_datetime(matter.get("last_synced_at"))
        status = matter.get("sync_status")
        warnings: list[str] = []
        if not last_checked:
            warnings.append("Court data has never been refreshed.")
        else:
            age_days = (datetime.now(timezone.utc) - last_checked).days
            if age_days >= 7:
                warnings.append(f"Court data was last checked {age_days} days ago.")
        if status in {"refresh_failed", "provider_unavailable"}:
            warnings.append("The last court-data refresh did not complete.")
        return warnings

    def _readiness_warnings(
        self,
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
        snapshot: dict[str, Any] | None,
        source_coverage: dict[str, Any] | None = None,
    ) -> list[str]:
        warnings: list[str] = []
        next_date = self._parse_date(matter.get("next_date"))
        lifecycle_state = self._case_lifecycle_state(matter)
        terminal_lifecycle = lifecycle_state in {"disposed", "abated", "transferred"}
        if not matter.get("next_date") and not terminal_lifecycle:
            warnings.append("Matter has no next hearing date.")
        elif matter.get("next_date") and terminal_lifecycle:
            warnings.append(
                "Case is marked disposed but court data still reports a listed date. "
                "Verify any pending IA/application before treating the file as closed."
            )
        elif (
            normalize_court_status(matter.get("status")) == "active"
            and next_date
            and (datetime.now(timezone.utc).date() - next_date).days > 180
        ):
            warnings.append(
                "Last known hearing was over 6 months ago. Court record may be stale "
                "or the matter may have been disposed."
            )
        limitation_date = self._parse_date(matter.get("limitation_date"))
        if limitation_date:
            days_until_limitation = (
                limitation_date - datetime.now(timezone.utc).date()
            ).days
            if days_until_limitation < 0:
                warnings.append(
                    "Limitation date appears overdue. Verify the basis before relying on readiness."
                )
            elif days_until_limitation <= 30:
                warnings.append(
                    f"Limitation date is {days_until_limitation} day(s) away. "
                    "Verify the basis before relying on readiness."
                )
        if not timeline:
            warnings.append("Matter has no timeline events.")
        if not obligations:
            # Distinguish "extraction not run" from "extraction ran, zero found"
            order_docs = [
                d
                for d in documents
                if d.get("role") == "order" and d.get("parsed_available")
            ]
            if order_docs:
                warnings.append(
                    f"{len(order_docs)} order(s) available but not yet analyzed. Run extraction for better readiness."
                )
            else:
                warnings.append("Matter has no obligation candidates.")
        if not documents:
            warnings.append("Matter has no linked documents.")
        overdue_obligation = self._first_overdue_verified_obligation(obligations)
        if overdue_obligation:
            warnings.append(
                f"Overdue verified obligation: {self._short_text(overdue_obligation.get('description'))}"
            )
        if matter.get("import_snapshot_id") and not snapshot:
            warnings.append("Matter import snapshot metadata could not be read.")
        if snapshot and self.is_snapshot_expired(snapshot):
            warnings.append("Matter source snapshot retention has expired.")
        if source_coverage and source_coverage.get("latest_hearing_missing_source"):
            warnings.append(
                "Latest hearing has no order or note. Readiness may be incomplete."
            )
        warnings.extend(self._practitioner_readiness_warnings(matter, timeline))
        return list(dict.fromkeys(warnings))

    def _practitioner_readiness_warnings(
        self,
        matter: dict[str, Any],
        timeline: list[dict[str, Any]],
    ) -> list[str]:
        text = court_signal_text(
            matter.get("status"),
            matter.get("court_stage"),
            matter.get("current_purpose"),
            matter.get("last_business_text"),
        )
        next_date = self._parse_date(matter.get("next_date"))
        next_date_text = next_date.isoformat() if next_date else None
        warnings: list[str] = []

        if has_compliance_signal(text):
            if next_date_text:
                warnings.append(
                    f"Compliance listing on {next_date_text}. Verify the court direction, proof filed, "
                    "and documents before the date."
                )
            else:
                warnings.append(
                    "Court record shows compliance stage. Verify the direction and proof even though "
                    "no next date is reported."
                )
        if has_part_heard_signal(text):
            if next_date_text:
                warnings.append(
                    f"Part-heard matter listed on {next_date_text}. Prepare continuation from the last "
                    "argument or hearing point."
                )
            else:
                warnings.append(
                    "Part-heard matter has no next listing. Monitor the cause list and prepare immediately."
                )
        if has_reserved_signal(text) and not next_date_text:
            warnings.append(
                "Judgment/order is reserved. No preparation hearing is listed; monitor pronouncement "
                "and cause-list updates."
            )
        if has_sine_die_signal(text):
            warnings.append(
                "Matter is adjourned sine die. Verify what application or filing is needed to revive it."
            )

        exparte_event = self._latest_timeline_event_with_signal(
            timeline, has_exparte_signal
        )
        if exparte_event and self._has_later_timeline_signal(
            timeline,
            after_event=exparte_event,
            predicate=has_reopened_or_set_aside_signal,
        ):
            exparte_event = None
        if exparte_event:
            event_date = exparte_event.get("event_date")
            date_text = f" on {event_date}" if event_date else ""
            warnings.append(
                f"Ex-parte event recorded{date_text}. If representing the absent side, "
                "review restoration or set-aside steps urgently."
            )
        return warnings

    def _latest_timeline_event_with_signal(
        self,
        timeline: list[dict[str, Any]],
        predicate: Callable[[Any], bool],
    ) -> dict[str, Any] | None:
        matches = [
            event
            for event in timeline
            if predicate(self._timeline_event_signal_text(event))
        ]
        if not matches:
            return None
        return max(matches, key=lambda event: event.get("event_date") or "")

    def _has_later_timeline_signal(
        self,
        timeline: list[dict[str, Any]],
        *,
        after_event: dict[str, Any],
        predicate: Callable[[Any], bool],
    ) -> bool:
        event_date = str(after_event.get("event_date") or "")
        if not event_date:
            return False
        return any(
            str(candidate.get("event_date") or "") > event_date
            and predicate(self._timeline_event_signal_text(candidate))
            for candidate in timeline
        )

    def _timeline_event_signal_text(self, event: dict[str, Any]) -> str:
        return court_signal_text(
            event.get("title"),
            event.get("description"),
            event.get("business_text"),
            event.get("hearing_note"),
            event.get("note_directions") or [],
        )

    def _case_lifecycle_state(self, matter: dict[str, Any]) -> str:
        lifecycle = matter.get("case_lifecycle") or {}
        if isinstance(lifecycle, dict):
            state = str(lifecycle.get("state") or "").lower()
            if state:
                return state
        if hasattr(lifecycle, "state"):
            state = str(getattr(lifecycle, "state") or "").lower()
            if state:
                return state
        return normalize_court_status(matter.get("status"))

    def _first_overdue_verified_obligation(
        self, obligations: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        today = datetime.now(timezone.utc).date()
        overdue = []
        for obligation in obligations:
            review_status = str(
                obligation.get("review_status") or obligation.get("status") or ""
            ).lower()
            if review_status not in {"verified", "edited", "accepted"}:
                continue
            if (obligation.get("lifecycle_status") or "open") not in {
                "open",
                "in_progress",
            }:
                continue
            due_date = self._parse_date(obligation.get("due_date"))
            if due_date and due_date < today:
                overdue.append((due_date, obligation))
        return sorted(overdue, key=lambda item: item[0])[0][1] if overdue else None

    def _short_text(self, value: Any, *, limit: int = 120) -> str:
        text = " ".join(str(value or "").split())
        return text[:limit].rstrip() if text else "Review overdue obligation"

    def _source_coverage_summary(
        self,
        timeline: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
        documents: list[dict[str, Any]],
    ) -> dict[str, Any]:
        order_documents = [
            document for document in documents if document.get("role") == "order"
        ]
        orders_analyzed = len(
            [
                document
                for document in order_documents
                if document.get("status") in {"processed", "completed"}
            ]
        )
        unavailable_order_ids = {
            obligation.get("source_order_id")
            for obligation in obligations
            if obligation.get("source_order_id")
            and obligation.get("source_order_pdf_status") in {"unavailable", "failed"}
        }
        orders_missing_pdf = len(unavailable_order_ids)
        hearing_count = len(timeline)
        latest_missing = self._latest_hearing_missing_order_or_note(timeline)
        summary = (
            f"Based on {orders_analyzed} order{'s' if orders_analyzed != 1 else ''} analyzed "
            f"out of {hearing_count} hearing{'s' if hearing_count != 1 else ''}. "
            f"{orders_missing_pdf} order{'s' if orders_missing_pdf != 1 else ''} have no PDF."
        )
        return {
            "summary": summary,
            "orders_analyzed": orders_analyzed,
            "hearings_total": hearing_count,
            "orders_missing_pdf": orders_missing_pdf,
            "order_documents_total": len(order_documents),
            "latest_hearing_missing_source": latest_missing,
        }

    def _latest_hearing_missing_order_or_note(
        self, timeline: list[dict[str, Any]]
    ) -> bool:
        dated_events = [event for event in timeline if event.get("event_date")]
        if not dated_events:
            return False
        latest = sorted(
            dated_events, key=lambda event: str(event.get("event_date") or "")
        )[-1]
        has_order = bool(
            latest.get("linked_document_id") or latest.get("source_order_id")
        )
        has_note = (
            bool(latest.get("hearing_note"))
            or latest.get("source_type") in {"lawyer_note", "user_manual"}
            or latest.get("event_type")
            in {
                "hearing_outcome",
                "post_hearing_note",
            }
        )
        return not has_order and not has_note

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
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    def _matter_parties(self, matter: dict[str, Any]) -> str:
        petitioners = matter.get("petitioners") or []
        respondents = matter.get("respondents") or []
        client = (
            petitioners[0] if petitioners else matter.get("client_name") or "Client"
        )
        opponent = respondents[0] if respondents else matter.get("opponent_name")
        return f"{client} vs {opponent}" if opponent else client

    def _timeline_source_ref(self, event: dict[str, Any]) -> str:
        return event.get("source_ref") or f"timeline:{event.get('event_id')}"

    def _obligation_source_ref(self, obligation: dict[str, Any]) -> str:
        return (
            obligation.get("source_ref") or f"obligation:{obligation.get('action_id')}"
        )

    def _change_signal_source_refs(self, signals: list[dict[str, Any]]) -> list[str]:
        return [
            signal.get("source_ref") or f"change_signal:{signal.get('change_id')}"
            for signal in signals
        ]
