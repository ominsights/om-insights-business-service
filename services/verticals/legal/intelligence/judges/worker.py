"""Async Legal faithfulness judge execution.

Judge findings are not legal truth. They are QA evidence for the monthly review
loop and for future deterministic rule promotion after human review. This worker
must never fail or mutate the completed summary itself beyond compact internal
metadata.
"""

from __future__ import annotations

from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.intelligence.judges.ce_request import build_faithfulness_judge_payload
from services.verticals.legal.intelligence.judges.ce_response import (
    faithfulness_judge_unavailable,
    parse_faithfulness_judge_response,
)


def run_faithfulness_judge_job(
    *,
    context_engine_adapter,
    settings,
    business_id: str,
    user_id: str,
    matter_id: str,
    project_id: str | None,
    run_id: str,
    judge_packet: dict[str, Any],
    source_packet_hash: str | None,
    ce_tier: str,
    token_budget: dict[str, Any],
):
    """Call the observe-only judge tool and return a safe result object."""

    if not context_engine_adapter:
        return faithfulness_judge_unavailable(
            source_packet_hash=source_packet_hash,
            reason="Context Engine adapter is not configured",
        )
    payload = build_faithfulness_judge_payload(
        business_id=business_id,
        user_id=user_id or "system:legal-matter-summary",
        matter_id=matter_id,
        project_id=project_id,
        run_id=run_id,
        judge_packet=judge_packet,
        tier=ce_tier or PlanCode.FREE.value,
        token_budget=token_budget,
        timeout_seconds=settings.legal_intelligence_faithfulness_judge_timeout_seconds,
    )
    try:
        ce_response = context_engine_adapter.extract_structured(payload, request_id=run_id)
    except (
        ContextEngineTimeoutError,
        ContextEngineUnavailableError,
        ContextEngineAdapterError,
    ) as exc:
        return faithfulness_judge_unavailable(
            source_packet_hash=source_packet_hash,
            reason=str(exc),
        )
    return parse_faithfulness_judge_response(
        ce_response,
        source_packet_hash=source_packet_hash,
    )


def merge_judge_metadata(
    *,
    existing_metadata: dict[str, Any],
    judge_result,
    observation_id: str | None,
) -> dict[str, Any]:
    """Merge async judge facts into compact Legal intelligence metadata."""

    next_metadata = dict(existing_metadata or {})
    findings = list(getattr(judge_result, "findings", []) or [])
    high_count = len([finding for finding in findings if getattr(finding, "severity", None) == "high"])
    next_metadata.update(
        {
            "judge_status": getattr(judge_result, "status", "ok"),
            "judge_verdict": getattr(judge_result, "faithfulness_verdict", None),
            "judge_finding_count": len(findings),
            "judge_high_severity_count": high_count,
            "observation_id": observation_id or next_metadata.get("observation_id"),
        }
    )
    return next_metadata
