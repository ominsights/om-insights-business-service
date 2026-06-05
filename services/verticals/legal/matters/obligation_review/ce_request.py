"""CE request construction for Legal matter obligation review."""

from __future__ import annotations

from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.verticals.legal.matters.obligation_review.constants import OBLIGATION_REVIEW_TOOL


def build_obligation_review_ce_payload(
    *,
    service: Any,
    business_id: str,
    matter: dict[str, Any],
    run: dict[str, Any],
    matter_obligation_packet: dict[str, Any],
    document_ids: list[str],
) -> dict[str, Any]:
    """Return the structured-extraction payload for the review worker."""

    timeout_seconds = getattr(service.settings, "obligation_review_ce_timeout_seconds", 120)
    plan_code = run.get("plan_code") or PlanCode.FREE
    token_budget = int(run.get("token_budget") or service.derive_token_budget(plan_code, "obligation_extraction"))
    return {
        "business_id": business_id,
        "user_id": run.get("requested_by") or "system:legal-obligation-review",
        "domain": "legal",
        "tier": service._ce_tier_for_plan(plan_code),
        "project_id": matter.get("linked_project_id"),
        "document_ids": document_ids,
        "query": (
            "Review the supplied Legal matter obligation packet and return source-linked obligation candidates. "
            "Use only original matter sources. Do not use external research. "
            "Do not treat the brief orientation as evidence."
        ),
        "response_mode": "raw_json",
        "token_budget": token_budget,
        "active_tools": [OBLIGATION_REVIEW_TOOL],
        "request_id": run["run_id"],
        "metadata": {
            "operation": "legal_matter_obligation_review",
            "vertical": "legal",
            "matter_id": matter.get("matter_id"),
            "source_packet_hash": matter_obligation_packet.get("packet_hash"),
            "matter_obligation_packet": matter_obligation_packet,
            "execution_policy": {
                "allowed_tools": [OBLIGATION_REVIEW_TOOL],
                "max_tool_calls": 1,
                "skip_cache": True,
                "tool_stage_deadline_seconds": timeout_seconds,
                "tool_execution_timeout_seconds": timeout_seconds,
            },
        },
    }
