"""Context Engine request construction for Legal matter AI summaries.

This file is the outbound CE contract for the summary workflow. It translates a
Legal matter intelligence packet into the structured-extraction payload CE expects. Business
Service still owns the workflow state and source validation; CE owns prompt
assembly, tool execution, and LLM orchestration.

Prompt ownership rule:
keep the BS query compact and mode-explicit. The durable prompt contract lives
in the MCP `legal_case_intelligence_brief` tool, while BS supplies the source
packet, generation mode, research policy, idempotency, and source hashes. If
real briefs drift, first inspect the MCP tool prompt and whether the packet
contains the source deltas needed to justify the change.
"""

from __future__ import annotations

from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.verticals.legal.matters.summary.constants import LEGAL_RESEARCH_TOOL_CHAIN, MATTER_AI_SUMMARY_TOOL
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
        matter_intelligence_packet: dict[str, Any],
    ) -> dict[str, Any]:
        """Return the full CE request for the `legal_case_intelligence_brief` tool.

        This worker path is allowed to request a longer tool deadline because it
        is not a browser-visible synchronous Ask AI call. Cache is skipped so
        the user-triggered brief is based on the current source packet.
        """
        generation_mode = str(summary.get("generation_mode") or "initial")
        research_policy = str(summary.get("research_policy") or "bounded_research")
        research_instruction = (
            "Reuse the previous legal research manifest. Do not claim new provider research ran."
            if research_policy == "reuse_existing"
            else "Use current_research from the packet when present. If absent, warn that provider-backed research "
            "was unavailable for this run."
        )
        return {
            "business_id": business_id,
            "user_id": summary.get("generated_by") or "system:legal-matter-summary",
            "domain": "legal",
            "tier": self._ce_tier_for_plan(PlanCode.FREE),
            "project_id": matter.get("linked_project_id"),
            "query": (
                "Generate a complete Legal matter intelligence brief from the provided packet. "
                "Use matter_intelligence_packet.generation_mode as the mode. "
                "For delta_aware_refresh, compare source_context.source_delta with previous_summary and preserve "
                "stable sections unless the delta materially changes them. Return a complete updated brief, "
                "not patch operations. Treat withheld or absent provider fields as unknown, not adverse facts. "
                f"Research policy: {research_policy}. {research_instruction}"
            ),
            "response_mode": "raw_json",
            "token_budget": self.derive_token_budget(PlanCode.FREE, "matter_ai_summary"),
            "active_tools": [MATTER_AI_SUMMARY_TOOL],
            "request_id": run_id,
            "metadata": {
                "operation": "legal_case_intelligence_brief",
                "vertical": "legal",
                "matter_id": matter.get("matter_id"),
                "source_snapshot_id": summary.get("source_snapshot_id"),
                "summary_source_hash": summary.get("summary_source_hash"),
                "summary_input_hash": summary.get("summary_input_hash"),
                "generation_mode": generation_mode,
                "research_policy": research_policy,
                "base_summary_id": summary.get("base_summary_id"),
                "matter_intelligence_packet": matter_intelligence_packet,
                "execution_policy": {
                    "allowed_tools": [MATTER_AI_SUMMARY_TOOL],
                    "max_tool_calls": 2,
                    "return_artifacts": ["research_results", "research_manifest"],
                    "skip_cache": True,
                    "tool_stage_deadline_seconds": self.settings.matter_ai_summary_ce_timeout_seconds,
                    "tool_execution_timeout_seconds": self.settings.matter_ai_summary_ce_timeout_seconds,
                },
            },
        }

    def _matter_ai_summary_research_ce_payload(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        run_id: str,
        matter_intelligence_packet: dict[str, Any],
    ) -> dict[str, Any]:
        """Return the CE request that runs the existing provider-backed research chain.

        This is deliberately separate from the summary generation call. The brief
        tool should write the complete updated brief from supplied sources; it
        should not pretend it can call Indian Kanoon from inside a template
        prompt. Separating the calls keeps normal refreshes cheap and makes
        research spend explicit in the worker trace.
        """

        return {
            "business_id": business_id,
            "user_id": summary.get("generated_by") or "system:legal-matter-summary",
            "domain": "legal",
            "tier": self._ce_tier_for_plan(PlanCode.FREE),
            "project_id": matter.get("linked_project_id"),
            "query": (
                "Run bounded provider-backed Indian legal research for this Legal matter intelligence packet. "
                "Build a search query only from source-backed matter facts and return research_results."
            ),
            "response_mode": "raw_json",
            "token_budget": self.derive_token_budget(PlanCode.FREE, "matter_ai_summary"),
            "active_tools": list(LEGAL_RESEARCH_TOOL_CHAIN),
            "request_id": run_id,
            "metadata": {
                "operation": "legal_case_intelligence_research",
                "vertical": "legal",
                "matter_id": matter.get("matter_id"),
                "source_snapshot_id": summary.get("source_snapshot_id"),
                "summary_input_hash": summary.get("summary_input_hash"),
                "generation_mode": summary.get("generation_mode") or "initial",
                "research_policy": summary.get("research_policy") or "bounded_research",
                "matter_intelligence_packet": matter_intelligence_packet,
                "execution_policy": {
                    "allowed_tools": list(LEGAL_RESEARCH_TOOL_CHAIN),
                    "max_tool_calls": 3,
                    "return_artifacts": ["legal_research_query", "authority_results", "research_results"],
                    "skip_cache": False,
                    "tool_stage_deadline_seconds": self.settings.matter_ai_summary_ce_timeout_seconds,
                    "tool_execution_timeout_seconds": self.settings.matter_ai_summary_ce_timeout_seconds,
                },
            },
        }
