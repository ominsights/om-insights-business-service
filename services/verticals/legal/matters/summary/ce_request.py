"""Context Engine request construction for Legal matter AI summaries.

This file is the outbound CE contract for the summary workflow. It translates a
Legal matter brief into the structured-extraction payload CE expects. Business
Service still owns the workflow state and source validation; CE owns prompt
assembly, tool execution, and LLM orchestration.
"""

from __future__ import annotations

from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.verticals.legal.matters.summary.constants import MATTER_AI_SUMMARY_TOOL
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryCERequestMixin(LegalMatterAISummaryHostContract):
    """Build the CE structured-extraction payload for matter summaries."""

    def _matter_ai_summary_ce_payload(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        run_id: str,
        matter_brief: dict[str, Any],
    ) -> dict[str, Any]:
        """Return the full CE request for the `legal_case_summary_generation` tool.

        This worker path is allowed to request a longer tool deadline because it
        is not a browser-visible synchronous Ask AI call. Cache is skipped so a
        regenerated imported-matter summary is based on the current snapshot.
        """
        return {
            "business_id": business_id,
            "user_id": summary.get("generated_by") or "system:legal-matter-summary",
            "domain": "legal",
            "tier": self._ce_tier_for_plan(PlanCode.FREE),
            "project_id": matter.get("linked_project_id"),
            "query": (
                "Generate the imported legal matter AI summary from the provided matter brief. "
                "Use the matter brief temporal context: future dates are upcoming listings, "
                "not hearings already held."
            ),
            "response_mode": "raw_json",
            "token_budget": self.derive_token_budget(PlanCode.FREE, "matter_ai_summary"),
            "active_tools": [MATTER_AI_SUMMARY_TOOL],
            "request_id": run_id,
            "metadata": {
                "operation": "legal_matter_summary_generation",
                "vertical": "legal",
                "matter_id": matter.get("matter_id"),
                "source_snapshot_id": summary.get("source_snapshot_id"),
                "source_normalized_hash": summary.get("source_normalized_hash"),
                "matter_brief": matter_brief,
                "execution_policy": {
                    "allowed_tools": [MATTER_AI_SUMMARY_TOOL],
                    "max_tool_calls": 5,
                    "return_artifacts": ["research_results"],
                    "skip_cache": True,
                    "tool_stage_deadline_seconds": self.settings.matter_ai_summary_ce_timeout_seconds,
                    "tool_execution_timeout_seconds": self.settings.matter_ai_summary_ce_timeout_seconds,
                },
            },
        }
