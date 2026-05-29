"""Token-budget capping for Legal intelligence packets.

The capper protects the CE call from unbounded court payloads. It trims optional
evidence in a deterministic order while preserving matter identity and temporal
edges.
"""

from __future__ import annotations

import json
from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligencePacketCapperMixin(LegalMatterAISummaryHostContract):
    """Trim lower-priority evidence after the packet has been assembled."""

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
        # Delta-aware refresh depends on the prior brief to preserve the
        # lawyer's mental model. Trim broad/optional evidence before trimming
        # previous_summary or the source packet that explains what changed.
        trim_plan = (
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
            ("source_context", "matter_source_packet", False, False),
            ("previous_summary", "summary_sections", False, False),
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
            ("source_context", "source_manifest"),
            ("source_context", "trust_states"),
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
            # court_evidence is a grouped convenience mirror of top-level
            # sections. Under tight caps, remove the duplicate grouping before
            # sacrificing the previous brief anchor for delta-aware refresh.
            ("court_evidence", "provider_evidence"),
            ("court_evidence", "change_signals"),
            ("court_evidence", "obligation_candidates"),
            ("court_evidence", "recent_orders"),
            ("court_evidence", "timeline_highlights"),
            ("court_evidence", "procedural_posture"),
            ("source_context", "matter_source_packet"),
            ("previous_summary", "summary_sections"),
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
