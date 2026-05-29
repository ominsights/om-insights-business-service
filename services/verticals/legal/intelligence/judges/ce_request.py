"""CE payload builder for the Legal faithfulness judge tool."""

from __future__ import annotations

from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.verticals.legal.matters.summary.constants import LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TOOL


def build_faithfulness_judge_packet(
    *,
    summary_id: str,
    matter_id: str,
    generation_mode: str,
    research_policy: str,
    summary_sections: dict[str, Any],
    brief_change_summary: dict[str, Any],
    matter_intelligence_packet: dict[str, Any],
    previous_summary: dict[str, Any] | None,
    research_results: dict[str, Any],
    source_packet_hash: str | None,
) -> dict[str, Any]:
    """Build the bounded evidence packet sent to the judge.

    The judge sees the same curated source packet that generated the brief. It
    does not receive unbounded raw provider JSON because wrong/noisy raw data in
    a legal brief QA pass is worse than missing context. Raw snapshots remain
    available for corpus learning and deliberate packet upgrades.
    """

    provider_evidence = matter_intelligence_packet.get("provider_evidence")
    provider_evidence = provider_evidence if isinstance(provider_evidence, dict) else {}
    source_context = matter_intelligence_packet.get("source_context")
    source_context = source_context if isinstance(source_context, dict) else {}
    current_research = matter_intelligence_packet.get("current_research")
    current_research = current_research if isinstance(current_research, dict) else research_results or {}
    previous_research = matter_intelligence_packet.get("previous_research")
    previous_research = previous_research if isinstance(previous_research, dict) else {}
    legal_intelligence = provider_evidence.get("legal_intelligence")
    legal_intelligence = legal_intelligence if isinstance(legal_intelligence, dict) else {}
    return {
        "summary_id": summary_id,
        "matter_id": matter_id,
        "generation_mode": generation_mode,
        "research_policy": research_policy,
        "summary_sections": summary_sections,
        "brief_change_summary": brief_change_summary,
        "court_record_facts": matter_intelligence_packet.get("court_record_facts") or {},
        "provider_evidence": provider_evidence,
        "source_context": source_context,
        "previous_summary": previous_summary,
        "current_research": current_research,
        "previous_research": previous_research,
        "source_ref_guide": source_context.get("source_ref_guide") or provider_evidence.get("source_ref_guide") or {},
        "source_quality": {
            "source_packet_hash": source_packet_hash,
            "classification": legal_intelligence.get("source_coverage") or {},
            "warnings": matter_intelligence_packet.get("warnings") or [],
        },
    }


def build_faithfulness_judge_payload(
    *,
    business_id: str,
    user_id: str,
    matter_id: str,
    project_id: str | None,
    run_id: str,
    judge_packet: dict[str, Any],
    tier: str | PlanCode,
    token_budget: dict[str, Any],
    timeout_seconds: int,
) -> dict[str, Any]:
    """Return the CE structured-extraction payload for the judge tool."""

    return {
        "business_id": business_id,
        "user_id": user_id,
        "domain": "legal",
        "tier": tier.value if isinstance(tier, PlanCode) else tier,
        "project_id": project_id,
        "query": (
            "Review the completed Legal matter intelligence brief against the provided source packet. "
            "Return structured faithfulness findings only. Do not rewrite the brief."
        ),
        "response_mode": "raw_json",
        "token_budget": token_budget,
        "active_tools": [LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TOOL],
        "request_id": run_id,
        "metadata": {
            "operation": LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TOOL,
            "vertical": "legal",
            "matter_id": matter_id,
            "faithfulness_judge_packet": judge_packet,
            "execution_policy": {
                "allowed_tools": [LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TOOL],
                "max_tool_calls": 1,
                "return_artifacts": ["faithfulness_judge"],
                "skip_cache": True,
                "tool_stage_deadline_seconds": timeout_seconds,
                "tool_execution_timeout_seconds": timeout_seconds,
            },
        },
    }
