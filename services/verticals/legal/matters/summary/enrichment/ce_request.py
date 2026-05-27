"""CE request construction for Legal matter summary enrichment."""

from __future__ import annotations

from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.verticals.legal.matters.summary.constants import MATTER_AI_SUMMARY_ENRICHMENT_TOOL


def matter_ai_summary_enrichment_ce_payload(
    *,
    service: Any,
    business_id: str,
    matter: dict[str, Any],
    summary: dict[str, Any],
    run_id: str,
    matter_source_packet: dict[str, Any],
) -> dict[str, Any]:
    """Return the CE structured-extraction payload for enrichment."""

    source_delta = matter_source_packet.get("source_delta") if isinstance(matter_source_packet, dict) else {}
    delta_documents = source_delta.get("documents") if isinstance(source_delta, dict) else []
    document_ids = [
        str(item.get("document_id"))
        for item in delta_documents or []
        if isinstance(item, dict) and item.get("document_id")
    ]
    key_issues = (
        (matter_source_packet.get("base_summary") or {})
        .get("summary_sections", {})
        .get("key_issues", [])
        if isinstance(matter_source_packet, dict)
        else []
    )
    key_issue_text = ", ".join(str(item) for item in key_issues[:6]) if isinstance(key_issues, list) else ""
    query = (
        "Enrich the completed Legal matter summary only from new source evidence. "
        "Retrieval focus: risks, duties, deadlines, obligations, missing documents, admissions, "
        "source removals, limitation, next hearing preparation. Preserve existing precedents and core facts. "
        "Use the matter source temporal context: future dates are upcoming listings, not hearings already held. "
        f"Existing key issues: {key_issue_text}"
    )
    payload = {
        "business_id": business_id,
        "user_id": summary.get("generated_by") or "system:legal-matter-summary",
        "domain": "legal",
        "tier": service._ce_tier_for_plan(PlanCode.FREE),
        "query": query,
        "response_mode": "raw_json",
        "token_budget": service.derive_token_budget(PlanCode.FREE, "matter_ai_summary"),
        "active_tools": [MATTER_AI_SUMMARY_ENRICHMENT_TOOL],
        "request_id": run_id,
        "metadata": {
            "operation": "legal_matter_summary_enrichment",
            "vertical": "legal",
            "matter_id": matter.get("matter_id"),
            "linked_project_id": matter.get("linked_project_id"),
            "summary_id": summary.get("summary_id"),
            "base_summary_id": summary.get("base_summary_id"),
            "source_delta_hash": summary.get("source_delta_hash"),
            "matter_source_packet": matter_source_packet,
            "execution_policy": {
                "allowed_tools": [MATTER_AI_SUMMARY_ENRICHMENT_TOOL],
                "max_tool_calls": 3,
                "return_artifacts": ["evidence_chunks"],
                "skip_cache": True,
                "tool_stage_deadline_seconds": service.settings.matter_ai_summary_ce_timeout_seconds,
                "tool_execution_timeout_seconds": service.settings.matter_ai_summary_ce_timeout_seconds,
            },
        },
    }
    if document_ids:
        payload["document_ids"] = document_ids
    return payload
