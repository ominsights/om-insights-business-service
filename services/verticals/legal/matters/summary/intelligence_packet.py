"""matter intelligence packet shaping for Legal matter AI summaries.

This file owns the compact, CE-facing representation of an imported Legal
matter. It is not persistence and it is not prompt writing. It selects the
matter facts, timeline highlights, orders, obligations, and change signals that
CE needs, then caps the payload so the worker cannot send an unbounded snapshot.

Future split rule: this file is allowed to be the packet-orchestration surface,
but provider-evidence extraction, source-ref guide shaping, and cap/compaction
should move into focused helpers if any one section grows materially. The product
goal is a stable CE contract, not a second normalizer hidden in packet code.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligencePacketMixin(LegalMatterAISummaryHostContract):
    """Build a compact CE-facing matter intelligence packet from normalized import data."""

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

    def _compact_legal_intelligence_classification(self, classification: dict[str, Any]) -> dict[str, Any]:
        """Keep classification useful for guards without letting field lists break prompt caps."""

        compact = {
            key: classification.get(key)
            for key in (
                "classification_id",
                "data_quality",
                "matter_category",
                "stage_specificity",
                "order_text_available",
                "authority_search_useful",
                "allowed_legal_markers",
                "forbidden_inferences",
                "summary_mode",
                "rule_hits",
            )
            if classification.get(key) not in (None, "", [], {})
        }
        raw_coverage_value = classification.get("source_coverage")
        raw_coverage = raw_coverage_value if isinstance(raw_coverage_value, dict) else {}
        coverage = {
            key: raw_coverage.get(key)
            for key in (
                "coverage_level",
                "source_states",
                "absence_proof_available",
            )
            if raw_coverage.get(key) not in (None, "", [], {})
        }
        examined_fields = coverage.get("examined_fields")
        if not isinstance(examined_fields, list):
            examined_fields = raw_coverage.get("examined_fields")
        if isinstance(examined_fields, list):
            coverage["examined_field_count"] = len(examined_fields)
        compact["source_coverage"] = coverage
        reference_context = classification.get("reference_context")
        if isinstance(reference_context, dict) and reference_context:
            compact["reference_context"] = self._compact_reference_context(reference_context)
        return compact

    def _compact_reference_context(self, reference_context: dict[str, Any]) -> dict[str, Any]:
        """Keep source-backed court shorthand clarity available under tight prompt caps."""

        return {
            "context_id": reference_context.get("context_id"),
            "resolutions": self._compact_items(
                reference_context.get("resolutions"),
                limit=24,
                fields=(
                    "raw_text",
                    "normalized_label",
                    "reference_type",
                    "resolution_status",
                    "confidence",
                    "lawyer_safe_explanation",
                    "source_refs",
                    "metadata",
                ),
            ),
            "ambiguities": self._compact_items(
                reference_context.get("ambiguities"),
                limit=16,
                fields=("raw_text", "reference_type", "reason", "safe_handling", "source_refs", "metadata"),
            ),
            "guidance": [str(item)[:220] for item in (reference_context.get("guidance") or [])[:3] if item],
            "source_coverage": self._compact_value(reference_context.get("source_coverage") or {}, 120),
        }

    def _compact_previous_summary(self, previous_summary: dict[str, Any] | None) -> dict[str, Any]:
        """Pass the prior brief as an anchor, not an invitation to rewrite it.

        The delta-aware CE prompt should keep the lawyer's mental model stable
        unless source changes genuinely require a different section. This compact
        prior-state block gives CE enough context to preserve unchanged sections.
        """

        if not isinstance(previous_summary, dict) or not previous_summary:
            return {}
        sections = (
            previous_summary.get("summary_sections")
            if isinstance(previous_summary.get("summary_sections"), dict)
            else {}
        )
        return self._compact_dict(
            {
                "summary_id": previous_summary.get("summary_id"),
                "completed_at": previous_summary.get("completed_at"),
                "generation_mode": previous_summary.get("generation_mode"),
                "research_policy": previous_summary.get("research_policy"),
                "summary_sections": self._compact_value(sections, 900),
                "brief_change_summary": previous_summary.get("brief_change_summary"),
            },
            max_value_chars=1200,
        )

    def _previous_research(self, previous_summary: dict[str, Any] | None) -> dict[str, Any]:
        """Carry previous research so normal refreshes can reuse it deliberately."""

        if not isinstance(previous_summary, dict) or not previous_summary:
            return {}
        return self._compact_dict(
            {
                "research_policy_hint": "reuse_existing_unless_refresh_research",
                "research_manifest": previous_summary.get("research_manifest"),
                "research_results": self._compact_value(previous_summary.get("research_results") or {}, 700),
            },
            max_value_chars=900,
        )

    def _current_research(self, current_research: dict[str, Any] | None) -> dict[str, Any]:
        """Carry research fetched for this run without making the summary tool call providers.

        The summary MCP tool is a complete-brief writer, not a nested provider
        orchestrator. When research is requested, BS first asks CE/MCP's
        research chain for provider-backed authorities, then embeds the bounded
        result here. This keeps normal refreshes cheap and makes research spend
        explicit.
        """

        if not isinstance(current_research, dict) or not current_research:
            return {}
        return self._compact_dict(
            {
                "research_policy_hint": current_research.get("research_policy_hint"),
                "research_results": self._compact_value(current_research.get("research_results") or {}, 900),
                "research_manifest": self._compact_value(current_research.get("research_manifest") or {}, 500),
                "warnings": current_research.get("warnings") or [],
            },
            max_value_chars=1000,
        )

    def _cap_matter_intelligence_packet(self, pkt: dict[str, Any]) -> dict[str, Any]:
        """Trim lower-priority evidence lists until the pkt fits the size cap.

        Core matter identity stays intact. Lists are reduced in reverse priority
        order so the prompt retains identity and the most compact high-value
        context before optional evidence detail.
        """
        max_chars = int(
            getattr(
                self.settings,
                "matter_ai_summary_intelligence_packet_max_chars",
                0,
            )
            or 0
        )
        max_chars = max(max_chars, 2000)
        payload = json.dumps(pkt, sort_keys=True, separators=(",", ":"), default=str)
        if len(payload) <= max_chars:
            pkt["truncated"] = False
            return pkt
        trimmed = json.loads(payload)
        truncated_sections: list[str] = []
        # Reserve room for truncation metadata before the final JSON length
        # check, otherwise the act of explaining truncation can breach the cap.
        trim_target_chars = max(1000, max_chars - 350)
        trim_plan = (
            ("source_context", "matter_source_packet", False, False),
            ("previous_summary", "summary_sections", False, False),
            ("current_research", "research_results", False, False),
            ("previous_research", "research_results", False, False),
            ("provider_evidence", "provider_analysis", False, False),
            ("source_ref_guide", "additional_refs", False, True),
            ("source_quality", "warnings", False, False),
            ("source_quality", "checks", False, False),
            ("change_signals", None, False, True),
            ("obligation_candidates", None, False, True),
            ("provider_evidence", "filed_documents", False, True),
            ("provider_evidence", "notices", False, True),
            ("provider_evidence", "cause_list_entries", False, True),
            ("provider_evidence", "applications", False, True),
            ("provider_evidence", "process_events", False, True),
            ("provider_evidence", "registry_status", False, True),
            ("provider_evidence", "registry_defects", False, True),
            ("provider_evidence", "connected_matters", False, True),
            ("provider_evidence", "lower_court_context", False, True),
            ("provider_evidence", "procedural_signals", False, True),
            ("provider_evidence", "monetary_direction_hints", False, True),
            ("provider_evidence", "parties", False, True),
            ("provider_evidence", "legal_provisions", False, True),
            ("recent_orders", None, False, True),
            ("timeline_highlights", None, True, True),
        )
        for parent, child, preserve_first, preserve_last in trim_plan:
            container = trimmed.get(parent)
            items = container.get(child) if child and isinstance(container, dict) else container
            if not isinstance(items, list):
                continue
            while (
                items
                and len(json.dumps(trimmed, sort_keys=True, separators=(",", ":"), default=str)) > trim_target_chars
            ):
                self._trim_pkt_list(items, preserve_first=preserve_first, preserve_last=preserve_last)
                if child and isinstance(container, dict):
                    container[child] = items
                else:
                    trimmed[parent] = items
                section_name = f"{parent}.{child}" if child else parent
                if section_name not in truncated_sections:
                    truncated_sections.append(section_name)
        trimmed["truncated"] = True
        trimmed["truncation_reason"] = "matter_intelligence_packet_max_chars"
        trimmed["truncated_sections"] = truncated_sections
        return self._drop_optional_sections_to_cap(
            trimmed,
            max_chars=max_chars,
            truncated_sections=truncated_sections,
        )

    def _compact_items(
        self,
        values: Any,
        *,
        limit: int,
        fields: tuple[str, ...],
    ) -> list[dict[str, Any]]:
        """Return a bounded list of compact dictionaries for one evidence group."""
        if not isinstance(values, list):
            return []
        return [
            self._compact_dict(
                {field: item.get(field) for field in fields if isinstance(item, dict)},
                max_value_chars=500,
            )
            for item in values[: max(int(limit), 0)]
            if isinstance(item, dict)
        ]

    def _compact_dict(self, value: dict[str, Any], *, max_value_chars: int) -> dict[str, Any]:
        """Drop empty values and cap string/list values for CE-safe metadata."""
        compact: dict[str, Any] = {}
        for key, item in value.items():
            if item in (None, "", [], {}):
                continue
            if isinstance(item, str):
                compact[key] = self._truncate_text(item, max_value_chars)
            elif isinstance(item, list):
                compact[key] = [
                    self._truncate_text(entry, 180) if isinstance(entry, str) else self._compact_value(entry, 180)
                    for entry in item[:10]
                    if entry not in (None, "", [], {})
                ]
            elif isinstance(item, dict):
                compact_value = self._compact_value(item, max(80, min(max_value_chars, 260)))
                if compact_value not in (None, "", [], {}):
                    compact[key] = compact_value
            else:
                compact[key] = item
        return compact

    def _compact_provider_evidence(self, normalized_payload: dict[str, Any]) -> dict[str, Any]:
        """Select normalized provider evidence that can materially shape the summary."""
        evidence = {
            "court_context": self._compact_dict(
                self._dict_or_empty(normalized_payload.get("court_context")),
                max_value_chars=260,
            ),
            "alternate_identifiers": self._compact_items(
                normalized_payload.get("alternate_identifiers"),
                limit=8,
                fields=("identifier_type", "value", "source_ref", "trust_state"),
            ),
            "legal_provisions": self._compact_items(
                normalized_payload.get("legal_provisions"),
                limit=10,
                fields=("raw_text", "act_name", "provision_reference", "provision_family", "source_ref"),
            ),
            "parties": self._compact_items(
                normalized_payload.get("parties"),
                limit=12,
                fields=(
                    "side",
                    "name",
                    "role",
                    "display_role",
                    "source_party_key",
                    "serial",
                    "advocates",
                    "source_ref",
                ),
            ),
            "procedural_signals": self._compact_items(
                normalized_payload.get("procedural_signals"),
                limit=8,
                fields=("signal_kind", "event_date", "title", "text_excerpt", "source_ref", "extraction_status"),
            ),
            "monetary_direction_hints": self._compact_items(
                normalized_payload.get("monetary_direction_hints"),
                limit=6,
                fields=("hint_kind", "event_date", "text_excerpt", "source_ref", "extraction_status"),
            ),
            "applications": self._compact_items(
                normalized_payload.get("applications"),
                limit=8,
                fields=(
                    "ia_number",
                    "particular",
                    "classification",
                    "filed_by",
                    "filing_date",
                    "filing_number",
                    "registration_date",
                    "status",
                    "respondent",
                    "action_type",
                    "bench_location",
                    "remark",
                    "source_ref",
                ),
            ),
            "process_events": self._compact_items(
                normalized_payload.get("process_events"),
                limit=6,
                fields=("process_id", "process_date", "title", "status", "recipient", "service_outcome"),
            ),
            "notices": self._compact_items(
                normalized_payload.get("notices"),
                limit=6,
                fields=("family", "record", "source_text", "source_ref"),
            ),
            "filed_documents": self._compact_items(
                normalized_payload.get("filed_documents"),
                limit=6,
                fields=("family", "record", "source_text", "source_ref"),
            ),
            "registry_defects": self._compact_items(
                normalized_payload.get("registry_defects"),
                limit=6,
                fields=("family", "record", "source_text", "source_ref"),
            ),
            "registry_status": self._compact_items(
                normalized_payload.get("registry_status"),
                limit=6,
                fields=(
                    "registry_status_type",
                    "value",
                    "status_date",
                    "source_text",
                    "source_ref",
                ),
            ),
            "criminal_context": self._compact_dict(
                self._dict_or_empty(normalized_payload.get("criminal_context")),
                max_value_chars=260,
            ),
            "connected_matters": self._compact_items(
                normalized_payload.get("connected_matters"),
                limit=6,
                fields=(
                    "relationship",
                    "case_number",
                    "filing_number",
                    "case_type",
                    "cnr_number",
                    "record",
                    "source_ref",
                ),
            ),
            "lower_court_context": self._compact_items(
                normalized_payload.get("lower_court_context"),
                limit=6,
                fields=("court_name", "case_number", "decision_date", "outcome", "record", "source_ref"),
            ),
            "caveats": self._compact_items(
                normalized_payload.get("caveats"),
                limit=4,
                fields=("family", "record", "source_text", "source_ref"),
            ),
            "cause_list_entries": self._compact_items(
                normalized_payload.get("cause_list_entries"),
                limit=6,
                fields=("listing_date", "listing_no", "case_number", "court_no", "judge", "status"),
            ),
            "provider_analysis": self._compact_items(
                (normalized_payload.get("provider_analysis") or {}).get("items")
                if isinstance(normalized_payload.get("provider_analysis"), dict)
                else None,
                limit=3,
                fields=("analysis_type", "filename", "record", "trust_state", "source_ref"),
            ),
        }
        return {key: value for key, value in evidence.items() if value not in (None, "", [], {})}

    def _compact_source_quality(self, normalized_payload: dict[str, Any]) -> dict[str, Any]:
        """Keep quality and provenance hints visible without sending raw provider data."""
        quality = self._dict_or_empty(normalized_payload.get("quality"))
        provider_transport = self._dict_or_empty(normalized_payload.get("provider_transport"))
        checks = [
            check
            for check in quality.get("checks", [])
            if isinstance(check, dict) and check.get("status") in {"warning", "invalid", "conflict"}
        ]
        compact = {
            "archetype": self._compact_dict(self._dict_or_empty(quality.get("archetype")), max_value_chars=180),
            "warnings": self._compact_items(
                quality.get("warnings"),
                limit=6,
                fields=("check_id", "code", "status", "severity", "message", "source_ref"),
            ),
            "checks": self._compact_items(
                checks,
                limit=6,
                fields=("check_id", "status", "severity", "message", "source_ref", "expected", "actual"),
            ),
            "source_coverage": self._compact_value(quality.get("source_coverage") or {}, 80),
            "provider_transport": self._compact_dict(
                {
                    "status": provider_transport.get("status"),
                    "message": provider_transport.get("message"),
                    "error": provider_transport.get("error"),
                    "request_id": provider_transport.get("request_id"),
                    "import_freshness": provider_transport.get("import_freshness"),
                },
                max_value_chars=180,
            ),
            "normalized_at": normalized_payload.get("normalized_at"),
        }
        return {key: value for key, value in compact.items() if value not in (None, "", [], {})}

    def _application_posture(self, normalized_payload: dict[str, Any]) -> dict[str, Any]:
        """Summarize application posture so IA-heavy matters are not reduced to dates."""
        applications = [
            item
            for item in self._list_or_empty(normalized_payload.get("applications"))
            if isinstance(item, dict)
        ]
        if not applications:
            return {}
        pending = [item for item in applications if self._is_pending_application(item)]
        latest_pending = self._latest_application(pending)
        latest_any = self._latest_application(applications)
        latest = latest_pending or latest_any
        return self._compact_dict(
            {
                "applications_total": len(applications),
                "pending_applications_total": len(pending),
                "latest_pending_or_recent_application": latest,
                "lawyer_check": (
                    "For IA-heavy tribunal matters, verify latest IA papers and registry status before "
                    "treating the listed date as the only preparation signal."
                ),
            },
            max_value_chars=420,
        )

    def _is_pending_application(self, item: dict[str, Any]) -> bool:
        status = str(item.get("status") or "").strip().lower()
        action = str(item.get("action_type") or "").strip().lower()
        terminal_markers = ("disposed", "dismissed", "allowed", "rejected", "closed")
        if any(marker in status for marker in terminal_markers):
            return False
        if any(marker in action for marker in terminal_markers):
            return False
        return "pending" in status or not status

    def _latest_application(self, applications: list[dict[str, Any]]) -> dict[str, Any]:
        dated: list[tuple[date, int, dict[str, Any]]] = []
        undated: list[tuple[int, dict[str, Any]]] = []
        for index, item in enumerate(applications):
            parsed = self._parse_date_value(item.get("registration_date")) or self._parse_date_value(
                item.get("filing_date")
            )
            if parsed:
                dated.append((parsed, index, item))
            else:
                undated.append((index, item))
        selected = max(dated, key=lambda candidate: (candidate[0], candidate[1]))[2] if dated else (
            undated[-1][1] if undated else {}
        )
        return self._compact_dict(
            {
                "ia_number": selected.get("ia_number"),
                "particular": selected.get("particular"),
                "filed_by": selected.get("filed_by"),
                "filing_date": selected.get("filing_date"),
                "registration_date": selected.get("registration_date"),
                "status": selected.get("status"),
                "respondent": selected.get("respondent"),
                "action_type": selected.get("action_type"),
                "bench_location": selected.get("bench_location"),
                "remark": selected.get("remark"),
                "source_ref": selected.get("source_ref"),
            },
            max_value_chars=260,
        )

    def _compact_source_ref_guide(self, normalized_payload: dict[str, Any]) -> dict[str, Any]:
        """Expose exact provider refs so downstream LLMs cite checkable sources.

        The full `source_index` is too large for the summary prompt, but without
        a compact guide the model often writes fuzzy labels such as "matter
        pkt" instead of exact refs. Keep the refs most likely to support
        status, dates, legal provisions, latest hearing posture, and title.
        """
        source_index = self._dict_or_empty(normalized_payload.get("source_index"))
        preferred_refs = (
            "matter:case_type_full",
            "matter:status",
            "matter:stage",
            "matter:current_purpose",
            "matter:next_date",
            "matter:last_hearing_date",
            "matter:last_business_text",
            "matter:title",
            "matter:court_name",
            "matter:cnr_number",
        )
        core_refs = [
            self._source_ref_entry(ref, source_index.get(ref))
            for ref in preferred_refs
            if isinstance(source_index.get(ref), dict)
        ]
        timeline_refs = []
        for item in reversed(self._list_or_empty(normalized_payload.get("timeline_events"))):
            if not isinstance(item, dict) or not item.get("source_ref"):
                continue
            timeline_refs.append(
                self._compact_dict(
                    {
                        "ref": item.get("source_ref"),
                        "date": item.get("event_date"),
                        "title": item.get("title"),
                        "value_excerpt": item.get("business_text") or item.get("description"),
                    },
                    max_value_chars=220,
                )
            )
            if len(timeline_refs) >= 6:
                break
        additional_refs = []
        for ref, entry in source_index.items():
            if ref in preferred_refs or not isinstance(entry, dict):
                continue
            source_type = str(entry.get("source_type") or "")
            if source_type not in {"legal_provision", "procedural_signal", "matter_field"}:
                continue
            additional_refs.append(self._source_ref_entry(str(ref), entry))
            if len(additional_refs) >= 8:
                break
        guide = {
            "citation_rule": (
                "Use exact ref strings from this guide in source_refs; "
                "do not write fuzzy labels like matter intelligence packet."
            ),
            "core_refs": [entry for entry in core_refs if entry],
            "timeline_refs": timeline_refs,
            "additional_refs": [entry for entry in additional_refs if entry],
        }
        return {key: value for key, value in guide.items() if value not in (None, "", [], {})}

    def _source_ref_entry(self, ref: str, entry: Any) -> dict[str, Any]:
        if not isinstance(entry, dict):
            return {}
        return self._compact_dict(
            {
                "ref": ref,
                "source_type": entry.get("source_type"),
                "value_excerpt": entry.get("raw_value_excerpt"),
                "trust_state": entry.get("trust_state"),
            },
            max_value_chars=220,
        )

    def _list_or_empty(self, value: Any) -> list[Any]:
        """Use only real lists from normalized provider payloads."""
        return value if isinstance(value, list) else []

    def _dict_or_empty(self, value: Any) -> dict[str, Any]:
        """Use only real dictionaries from normalized provider payloads."""
        return value if isinstance(value, dict) else {}

    def _today_utc_date(self) -> date:
        return datetime.now(timezone.utc).date()

    def _timeline_events_with_temporal_context(self, values: Any) -> list[Any]:
        """Label event dates so future listings are not misread as completed hearings."""
        if not isinstance(values, list):
            return []
        today = self._today_utc_date()
        annotated: list[Any] = []
        for item in values:
            if not isinstance(item, dict):
                annotated.append(item)
                continue
            event_date = self._parse_date_value(item.get("event_date"))
            if not event_date:
                annotated.append(dict(item))
                continue
            temporal_position = "completed_or_today" if event_date <= today else "upcoming"
            date_role = "completed_event_date" if event_date <= today else "listed_date_not_yet_heard"
            annotated.append(
                {
                    **item,
                    "temporal_position": temporal_position,
                    "date_role": date_role,
                }
            )
        return annotated

    def _edge_preserving_items(self, values: Any, *, limit: int, head_count: int) -> list[Any]:
        """Preserve initial context and latest procedural state for long histories."""
        if not isinstance(values, list):
            return []
        limit = max(int(limit), 0)
        if len(values) <= limit:
            return values
        head_count = min(max(int(head_count), 0), limit)
        tail_count = max(limit - head_count, 0)
        selected = [*values[:head_count], *values[-tail_count:]] if tail_count else values[:head_count]
        return selected[:limit]

    def _latest_dict(self, values: Any) -> dict[str, Any]:
        """Return a compact copy of the latest item in a provider-ordered list."""
        if not isinstance(values, list):
            return {}
        for item in reversed(values):
            if isinstance(item, dict) and item:
                return self._compact_dict(item, max_value_chars=360)
        return {}

    def _latest_completed_dict(self, values: Any) -> dict[str, Any]:
        """Return the latest event whose event date is not in the future."""
        item = self._dated_timeline_edge(values, future=False)
        return self._compact_dict(item, max_value_chars=360) if item else {}

    def _next_listed_dict(self, values: Any) -> dict[str, Any]:
        """Return the nearest future listing event, if the provider included one."""
        item = self._dated_timeline_edge(values, future=True)
        return self._compact_dict(item, max_value_chars=360) if item else {}

    def _dated_timeline_edge(self, values: Any, *, future: bool) -> dict[str, Any] | None:
        if not isinstance(values, list):
            return None
        today = self._today_utc_date()
        candidates: list[tuple[date, int, dict[str, Any]]] = []
        for index, item in enumerate(values):
            if not isinstance(item, dict):
                continue
            event_date = self._parse_date_value(item.get("event_date"))
            if not event_date:
                continue
            if future and event_date > today:
                candidates.append((event_date, index, item))
            elif not future and event_date <= today:
                candidates.append((event_date, index, item))
        if not candidates:
            return None
        key = min if future else max
        return key(candidates, key=lambda candidate: (candidate[0], candidate[1]))[2]

    def _parse_date_value(self, value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not isinstance(value, str):
            return None
        raw = value.strip()
        if not raw:
            return None
        try:
            if "T" in raw:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None

    def _trim_pkt_list(self, items: list[Any], *, preserve_first: bool, preserve_last: bool) -> None:
        """Trim a list while keeping edge items when they carry procedural meaning."""
        if len(items) <= 1:
            items.pop()
            return
        if preserve_first and preserve_last and len(items) > 2:
            items.pop(1)
            return
        if preserve_last:
            items.pop(0)
            return
        items.pop()

    def _drop_optional_sections_to_cap(
        self,
        pkt: dict[str, Any],
        *,
        max_chars: int,
        truncated_sections: list[str],
    ) -> dict[str, Any]:
        """Drop lower-priority optional objects if list trimming is not enough."""
        if self._pkt_length(pkt) <= max_chars:
            return pkt
        self._compact_legal_intelligence_for_cap(pkt, truncated_sections=truncated_sections)
        if self._pkt_length(pkt) <= max_chars:
            return pkt
        drop_paths = (
            ("source_context", "matter_source_packet"),
            ("source_context", "source_manifest"),
            ("source_context", "trust_states"),
            ("previous_summary", "summary_sections"),
            ("previous_research", "research_results"),
            ("provider_evidence", "provider_analysis"),
            ("source_quality", "provider_transport"),
            ("source_quality", "source_coverage"),
            ("source_quality", "archetype"),
            ("provider_evidence", "caveats"),
            ("provider_evidence", "criminal_context"),
            ("provider_evidence", "filed_documents"),
            ("provider_evidence", "notices"),
            ("provider_evidence", "cause_list_entries"),
            ("provider_evidence", "applications"),
            ("provider_evidence", "process_events"),
            ("provider_evidence", "registry_status"),
            ("provider_evidence", "registry_defects"),
            ("provider_evidence", "connected_matters"),
            ("provider_evidence", "lower_court_context"),
            ("provider_evidence", "procedural_signals"),
            ("provider_evidence", "monetary_direction_hints"),
            ("provider_evidence", "alternate_identifiers"),
            ("provider_evidence", "parties"),
            ("provider_evidence", "court_context"),
            ("provider_evidence", "legal_provisions"),
            ("provider_evidence", "legal_intelligence"),
            ("procedural_posture", "latest_order"),
            ("procedural_posture", "latest_recorded_timeline_event"),
            ("procedural_posture", "last_completed_timeline_event"),
            ("procedural_posture", "next_listed_timeline_event"),
        )
        for parent_key, child_key in drop_paths:
            parent = pkt.get(parent_key)
            if not isinstance(parent, dict) or child_key not in parent:
                continue
            parent.pop(child_key, None)
            if not parent:
                pkt.pop(parent_key, None)
            section_name = f"{parent_key}.{child_key}"
            if section_name not in truncated_sections:
                truncated_sections.append(section_name)
            if self._pkt_length(pkt) <= max_chars:
                return pkt
        return pkt

    def _compact_legal_intelligence_for_cap(
        self,
        pkt: dict[str, Any],
        *,
        truncated_sections: list[str],
    ) -> None:
        provider_evidence = pkt.get("provider_evidence")
        if not isinstance(provider_evidence, dict):
            return
        legal_intelligence = provider_evidence.get("legal_intelligence")
        if not isinstance(legal_intelligence, dict):
            return
        reference_context = legal_intelligence.get("reference_context")
        if isinstance(reference_context, dict):
            reference_context["resolutions"] = [
                self._compact_reference_context_item(item)
                for item in (reference_context.get("resolutions") or [])[:8]
                if isinstance(item, dict)
            ]
            reference_context["ambiguities"] = [
                self._compact_reference_context_item(item)
                for item in (reference_context.get("ambiguities") or [])[:6]
                if isinstance(item, dict)
            ]
            reference_context["guidance"] = [
                str(item)[:180] for item in (reference_context.get("guidance") or [])[:2] if item
            ]
            reference_context.pop("source_coverage", None)
            reference_context["truncated_for_prompt"] = True
            section_name = "provider_evidence.legal_intelligence.reference_context"
            if section_name not in truncated_sections:
                truncated_sections.append(section_name)
        rule_hits = legal_intelligence.get("rule_hits")
        if isinstance(rule_hits, list):
            legal_intelligence["rule_hit_count"] = len(rule_hits)
            legal_intelligence.pop("rule_hits", None)
            section_name = "provider_evidence.legal_intelligence.rule_hits"
            if section_name not in truncated_sections:
                truncated_sections.append(section_name)

    def _compact_reference_context_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            key: item.get(key)
            for key in (
                "raw_text",
                "normalized_label",
                "reference_type",
                "resolution_status",
                "confidence",
                "reason",
                "safe_handling",
                "lawyer_safe_explanation",
            )
            if item.get(key) not in (None, "", [], {})
        }

    def _pkt_length(self, pkt: dict[str, Any]) -> int:
        """Return the serialized size that CE will pay for in metadata."""
        return len(json.dumps(pkt, sort_keys=True, separators=(",", ":"), default=str))

    def _compact_value(self, value: Any, max_value_chars: int) -> Any:
        """Recursively cap nested normalized provider values for CE metadata."""
        if value in (None, "", [], {}):
            return None
        if isinstance(value, str):
            return self._truncate_text(value, max_value_chars)
        if isinstance(value, list):
            compact_items = []
            for item in value[:10]:
                if item in (None, "", [], {}):
                    continue
                compact_item = self._compact_value(item, max(60, max_value_chars))
                if compact_item not in (None, "", [], {}):
                    compact_items.append(compact_item)
            return compact_items
        if isinstance(value, dict):
            compact: dict[str, Any] = {}
            for key, item in list(value.items())[:20]:
                compact_item = self._compact_value(item, max(60, max_value_chars))
                if compact_item not in (None, "", [], {}):
                    compact[str(key)] = compact_item
            return compact
        return value
