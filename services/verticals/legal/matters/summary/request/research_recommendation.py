"""Backend-owned recommendation for optional Legal research refresh.

The UI may show a secondary "Refresh with research" action, but it never decides
when research is useful. These heuristics are intentionally conservative and
should be hardened with real matter telemetry rather than expanded by guesswork.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.source_context.court_signal_summary import court_signal_count
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryResearchRecommendationMixin(LegalMatterAISummaryHostContract):
    """Suggest optional provider-backed research without auto-spending tokens."""

    def _research_recommendation(
        self,
        *,
        base_summary: dict[str, Any],
        source_delta: dict[str, Any],
        full_manifest: dict[str, Any],
    ) -> dict[str, Any]:
        """Recommend optional legal research without deciding it in Angular.

        This is intentionally heuristic and conservative. It is a suggestion
        surface, not an automatic CE tool policy. Real usage should harden these
        thresholds by observing false positives and stale-brief complaints.
        """

        reason_codes: list[str] = []
        research_results = base_summary.get("research_results")
        research_manifest = base_summary.get("research_manifest")
        has_research_results = isinstance(research_results, dict) and bool(research_results)
        has_research_manifest = isinstance(research_manifest, dict) and bool(research_manifest)
        if not has_research_results:
            reason_codes.append("previous_brief_has_no_research")
        if not has_research_results and not has_research_manifest:
            reason_codes.append("previous_research_manifest_missing")

        document_delta_count = len(source_delta.get("documents") or [])
        note_delta_count = len(source_delta.get("lawyer_notes") or [])
        hearing_outcome_count = len(source_delta.get("hearing_outcomes") or [])
        signal_count = court_signal_count(source_delta)
        if document_delta_count >= 2:
            reason_codes.append("multiple_documents_changed")
        if note_delta_count >= 3:
            reason_codes.append("substantial_notes_changed")
        if hearing_outcome_count >= 2:
            reason_codes.append("multiple_hearing_outcomes_logged")
        if signal_count >= 2:
            reason_codes.append("multiple_court_signals")
        if self._source_delta_has_change_class(source_delta, "source_removed"):
            reason_codes.append("checked_material_removed")
        if self._delta_has_research_hint(source_delta):
            reason_codes.append("court_signal_suggests_research")

        if not reason_codes:
            return self._empty_research_recommendation()
        strong_codes = {
            "previous_brief_has_no_research",
            "checked_material_removed",
            "court_signal_suggests_research",
            "multiple_court_signals",
        }
        strength = "strong" if any(code in strong_codes for code in reason_codes) else "suggest"
        return {
            "show_option": True,
            "strength": strength,
            "reason_codes": reason_codes,
            "headline": (
                "Refresh with legal research is recommended."
                if strength == "strong"
                else "Refresh with legal research may help."
            ),
            "last_researched_at": base_summary.get("completed_at"),
            "source_counts": {
                "documents": len(full_manifest.get("documents") or []),
                "notes": len(full_manifest.get("notes") or []),
                "hearing_outcomes": len(full_manifest.get("hearing_outcomes") or []),
            },
        }

    def _empty_research_recommendation(self) -> dict[str, Any]:
        return {
            "show_option": False,
            "strength": "none",
            "reason_codes": [],
            "headline": None,
            "last_researched_at": None,
        }

    def _delta_has_research_hint(self, source_delta: dict[str, Any]) -> bool:
        for change in source_delta.get("court_snapshot_changes") or []:
            if not isinstance(change, dict):
                continue
            for signal in change.get("change_signals") or []:
                if isinstance(signal, dict) and signal.get("suggested_research_query"):
                    return True
        return False
