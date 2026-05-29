"""CE request builder for Legal intelligence schema repair.

The repair tool receives minimal structural context by design. It does not need
court facts, source packets, previous summaries, or raw provider data because it
is only allowed to reshape content already present in the failed response.
Less context means less chance that repair invents legal analysis.
"""

from __future__ import annotations

from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.verticals.legal.matters.summary.constants import LEGAL_INTELLIGENCE_SCHEMA_REPAIR_TOOL
from services.verticals.legal.matters.summary.schema_recovery.diagnostics import (
    LegalMatterSummarySchemaDiagnostic,
)


def build_schema_repair_payload(
    *,
    business_id: str,
    user_id: str,
    matter_id: str,
    run_id: str,
    generation_mode: str,
    diagnostic: LegalMatterSummarySchemaDiagnostic,
    tier: str | PlanCode,
    token_budget: dict[str, Any],
    timeout_seconds: int,
) -> dict[str, Any]:
    """Return the CE structured-extraction payload for repair-only execution."""

    repair_packet = {
        "schema_error_code": diagnostic.schema_error_code,
        "raw_failed_response": diagnostic.raw_response_text or diagnostic.raw_structured_data,
        "required_contract": _required_contract(),
        "generation_mode": generation_mode,
        "matter_id": matter_id,
    }
    return {
        "business_id": business_id,
        "user_id": user_id,
        "domain": "legal",
        "tier": tier.value if isinstance(tier, PlanCode) else tier,
        "query": (
            "Repair the malformed Legal matter intelligence brief JSON into the required schema. "
            "Only reshape existing content. Do not add legal analysis."
        ),
        "response_mode": "raw_json",
        "token_budget": token_budget,
        "active_tools": [LEGAL_INTELLIGENCE_SCHEMA_REPAIR_TOOL],
        "request_id": run_id,
        "metadata": {
            "operation": LEGAL_INTELLIGENCE_SCHEMA_REPAIR_TOOL,
            "vertical": "legal",
            "matter_id": matter_id,
            "schema_repair_packet": repair_packet,
            "execution_policy": {
                "allowed_tools": [LEGAL_INTELLIGENCE_SCHEMA_REPAIR_TOOL],
                "max_tool_calls": 1,
                "return_artifacts": ["schema_repair"],
                "skip_cache": True,
                "tool_stage_deadline_seconds": timeout_seconds,
                "tool_execution_timeout_seconds": timeout_seconds,
            },
        },
    }


def _required_contract() -> dict[str, Any]:
    return {
        "matter_ai_summary": {
            "headline": "string",
            "summary_sections": (
                "object with case_overview, current_status, key_issues, precedent_summary, "
                "risk_flags, lawyer_attention_points, source_refs"
            ),
            "brief_change_summary": "object",
            "research_results": "object",
            "research_manifest": "object",
            "warnings": "array",
            "model_metadata": "object",
        }
    }
