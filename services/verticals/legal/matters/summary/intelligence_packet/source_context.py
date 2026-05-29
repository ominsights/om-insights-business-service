"""Previous-summary and research context shaping for Legal intelligence packets.

This module keeps the lawyer's existing brief as an anchor for delta-aware
refreshes. CE receives enough prior state to preserve stable sections, but BS
does not attempt fragile patch application.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligenceSourceContextMixin(LegalMatterAISummaryHostContract):
    """Shape previous brief and research artifacts for the complete-brief CE tool."""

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
