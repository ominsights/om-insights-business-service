"""Top-level builder for Legal matter intelligence packets.

The builder assembles the CE-facing packet from trusted matter facts, curated
court evidence, previous-summary context, source-ledger context, and optional
research output. Specialized modules own evidence shaping and capping.

Future pattern rule:
if retained raw snapshots reveal useful provider fields, add them to the
smallest curated owner (`court_record_facts` for UI/matter truth,
`court_evidence` for source-linked AI context, or `source_context` for brief
refresh relevance). Do not bypass this packet by embedding raw provider JSON in
the prompt; absence is safer than noisy legal analysis.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.matters.summary.intelligence_packet.capper import (
    LegalMatterIntelligencePacketCapperMixin,
)
from services.verticals.legal.matters.summary.intelligence_packet.court_evidence import (
    LegalMatterIntelligenceCourtEvidenceMixin,
)
from services.verticals.legal.matters.summary.intelligence_packet.source_context import (
    LegalMatterIntelligenceSourceContextMixin,
)
from services.verticals.legal.matters.summary.intelligence_packet.utils import (
    LegalMatterIntelligencePacketUtilsMixin,
)


class LegalMatterIntelligencePacketMixin(
    LegalMatterIntelligenceCourtEvidenceMixin,
    LegalMatterIntelligenceSourceContextMixin,
    LegalMatterIntelligencePacketCapperMixin,
    LegalMatterIntelligencePacketUtilsMixin,
    LegalMatterAISummaryHostContract,
):
    """Build a compact CE-facing matter intelligence packet from normalized source data."""

    def _build_matter_intelligence_packet(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
        generation_mode: str = "initial",
        research_policy: str = "bounded_research",
        source_context: dict[str, Any] | None = None,
        previous_summary: dict[str, Any] | None = None,
        research_recommendation: dict[str, Any] | None = None,
        current_research: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create the compact matter intelligence packet embedded in CE request metadata.

        The persisted matter is preferred for business-owned fields, while the
        normalized provider snapshot fills gaps and provides imported artifacts.
        The `source_limits` block keeps truncation observable to CE and logs.
        """
        source_matter = normalized_payload.get("court_record_facts") if isinstance(normalized_payload, dict) else {}
        source_matter = source_matter if isinstance(source_matter, dict) else {}
        timeline_events = self._timeline_events_with_temporal_context(
            self._list_or_empty(normalized_payload.get("timeline_events"))
        )
        orders = self._list_or_empty(normalized_payload.get("orders"))
        next_date = matter.get("next_date") or source_matter.get("next_date")
        last_hearing_date = matter.get("last_hearing_date") or source_matter.get("last_hearing_date")
        pkt = {
            "schema_version": "legal_matter_intelligence_packet_v1",
            "generation_mode": generation_mode,
            "research_policy": research_policy,
            "matter": self._compact_dict(
                {
                    "matter_id": matter.get("matter_id"),
                    "title": matter.get("title") or source_matter.get("title"),
                    "cnr_number": matter.get("cnr_number") or source_matter.get("cnr_number"),
                    "court_name": matter.get("court_name") or source_matter.get("court_name"),
                    "court_type": matter.get("court_type") or source_matter.get("court_type"),
                    "case_type": matter.get("case_type") or source_matter.get("case_type"),
                    "case_type_full": matter.get("case_type_full") or source_matter.get("case_type_label"),
                    "case_number": matter.get("case_number") or source_matter.get("case_number"),
                    "filing_number": matter.get("filing_number") or source_matter.get("filing_number"),
                    "registration_number": matter.get("registration_number")
                    or source_matter.get("registration_number"),
                    "status": matter.get("status") or source_matter.get("case_status"),
                    "court_stage": matter.get("court_stage"),
                    "current_purpose": matter.get("current_purpose"),
                    "client_role": matter.get("client_role"),
                    "client_name": matter.get("client_name"),
                    "opponent_name": matter.get("opponent_name"),
                    "petitioners": matter.get("petitioners") or source_matter.get("petitioners"),
                    "respondents": matter.get("respondents") or source_matter.get("respondents"),
                    "advocates": matter.get("advocates") or source_matter.get("advocates"),
                    "respondent_advocates": matter.get("respondent_advocates")
                    or source_matter.get("respondent_advocates"),
                    "acts_sections": matter.get("acts_sections"),
                    "next_date": next_date,
                    "filing_date": matter.get("filing_date") or source_matter.get("filing_date"),
                    "registration_date": matter.get("registration_date") or source_matter.get("registration_date"),
                    "decision_date": matter.get("decision_date") or source_matter.get("decision_date"),
                    "first_hearing_date": matter.get("first_hearing_date") or source_matter.get("first_hearing_date"),
                    "last_hearing_date": last_hearing_date,
                    "last_business_text": matter.get("last_business_text"),
                    "provider_data_modified_at": matter.get("provider_data_modified_at"),
                    "case_duration_days": matter.get("case_duration_days"),
                    "hearing_count": matter.get("hearing_count"),
                    "order_count": matter.get("order_count"),
                    "judges": matter.get("judges") or source_matter.get("judges"),
                    "district": matter.get("district"),
                    "state": matter.get("state"),
                },
                max_value_chars=700,
            ),
            "court_record_facts": self._compact_dict(source_matter, max_value_chars=700),
            "procedural_posture": self._compact_dict(
                {
                    "status": matter.get("status") or source_matter.get("case_status"),
                    "stage": matter.get("court_stage"),
                    "current_purpose": matter.get("current_purpose"),
                    "next_date": next_date,
                    "last_hearing_date": last_hearing_date,
                    "last_business_text": matter.get("last_business_text"),
                    "as_of_date": self._today_utc_date().isoformat(),
                    "last_completed_timeline_event": self._latest_completed_dict(timeline_events),
                    "next_listed_timeline_event": self._next_listed_dict(timeline_events),
                    "latest_recorded_timeline_event": self._latest_dict(timeline_events),
                    "latest_order": self._latest_dict(orders),
                    "application_posture": self._application_posture(normalized_payload),
                },
                max_value_chars=500,
            ),
            "timeline_highlights": self._compact_items(
                self._edge_preserving_items(timeline_events, limit=12, head_count=2),
                limit=12,
                fields=(
                    "event_date",
                    "event_type",
                    "title",
                    "description",
                    "business_text",
                    "court_officer",
                    "next_purpose",
                    "next_hearing_date",
                    "temporal_position",
                    "date_role",
                    "importance",
                    "context_reasons",
                    "source_ref",
                    "source_order_ids",
                ),
            ),
            "recent_orders": self._compact_items(
                self._edge_preserving_items(orders, limit=8, head_count=1),
                limit=8,
                fields=(
                    "order_id",
                    "order_date",
                    "title",
                    "filename",
                    "text_excerpt",
                    "source_ref",
                    "pdf_status",
                    "document_id",
                    "text_available",
                    "markdown_available",
                ),
            ),
            "obligation_candidates": self._compact_items(
                normalized_payload.get("obligation_candidates"),
                limit=8,
                fields=(
                    "description",
                    "responsible_party",
                    "due_date",
                    "source_ref",
                    "proof_required",
                    "confidence",
                    "review_status",
                    "trust_state",
                ),
            ),
            "change_signals": self._compact_items(
                normalized_payload.get("change_signals"),
                limit=8,
                fields=(
                    "change_kind",
                    "title",
                    "description",
                    "severity",
                    "urgency",
                    "materiality_score",
                    "reason_codes",
                    "source_refs",
                    "action_hint",
                ),
            ),
            "provider_evidence": self._compact_provider_evidence(normalized_payload),
            "source_ref_guide": self._compact_source_ref_guide(normalized_payload),
            "source_quality": self._compact_source_quality(normalized_payload),
            "source_limits": {
                "timeline_events_total": len(timeline_events),
                "orders_total": len(orders),
                "obligation_candidates_total": len(
                    self._list_or_empty(normalized_payload.get("obligation_candidates"))
                ),
                "change_signals_total": len(self._list_or_empty(normalized_payload.get("change_signals"))),
                "applications_total": len(self._list_or_empty(normalized_payload.get("applications"))),
                "process_events_total": len(self._list_or_empty(normalized_payload.get("process_events"))),
                "registry_status_total": len(self._list_or_empty(normalized_payload.get("registry_status"))),
                "registry_defects_total": len(self._list_or_empty(normalized_payload.get("registry_defects"))),
                "connected_matters_total": len(self._list_or_empty(normalized_payload.get("connected_matters"))),
                "lower_court_context_total": len(self._list_or_empty(normalized_payload.get("lower_court_context"))),
            },
            "source_context": source_context if isinstance(source_context, dict) else {},
            "previous_summary": self._compact_previous_summary(previous_summary),
            "previous_research": self._previous_research(previous_summary),
            "current_research": self._current_research(current_research),
            "research_recommendation": research_recommendation if isinstance(research_recommendation, dict) else {},
        }
        pkt["court_evidence"] = {
            "procedural_posture": pkt["procedural_posture"],
            "timeline_highlights": pkt["timeline_highlights"],
            "recent_orders": pkt["recent_orders"],
            "obligation_candidates": pkt["obligation_candidates"],
            "change_signals": pkt["change_signals"],
            "provider_evidence": pkt["provider_evidence"],
            "source_ref_guide": pkt["source_ref_guide"],
            "source_quality": pkt["source_quality"],
            "source_limits": pkt["source_limits"],
        }
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if legal_intelligence:
            classification = legal_intelligence.classify_court_payload(
                matter=matter,
                normalized_payload=normalized_payload,
            )
            if classification:
                pkt.setdefault("provider_evidence", {})["legal_intelligence"] = (
                    self._compact_legal_intelligence_classification(classification.model_dump(mode="json"))
                )
        return self._cap_matter_intelligence_packet(pkt)
