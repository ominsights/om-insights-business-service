"""Parse observe-only Legal faithfulness judge responses."""

from __future__ import annotations

import json
from typing import Any

from models.verticals.legal import LegalFaithfulnessJudgeResult


def parse_faithfulness_judge_response(
    ce_response: dict[str, Any],
    *,
    source_packet_hash: str | None,
) -> LegalFaithfulnessJudgeResult:
    """Return a safe judge result.

    Invalid judge output becomes an `invalid` observation, never a failed
    summary. This keeps the QA layer honest without making the lawyer workflow
    brittle.
    """

    try:
        payload = _payload_from_response(ce_response)
        if "faithfulness_judge" in payload and isinstance(payload["faithfulness_judge"], dict):
            payload = payload["faithfulness_judge"]
        payload = dict(payload)
        _normalize_ce_wrapper_status(payload)
        metadata = payload.get("judge_metadata") if isinstance(payload.get("judge_metadata"), dict) else {}
        metadata.setdefault("source_packet_hash", source_packet_hash)
        payload["judge_metadata"] = metadata
        return LegalFaithfulnessJudgeResult.model_validate(payload)
    except Exception as exc:
        return LegalFaithfulnessJudgeResult(
            faithfulness_verdict="invalid",
            findings=[],
            status="invalid",
            judge_metadata={
                "source_packet_hash": source_packet_hash,
                "error_type": type(exc).__name__,
                "error": str(exc)[:600],
            },
        )


def faithfulness_judge_unavailable(
    *,
    source_packet_hash: str | None,
    reason: str,
) -> LegalFaithfulnessJudgeResult:
    """Build an unavailable judge result without raising."""

    return LegalFaithfulnessJudgeResult(
        faithfulness_verdict="unavailable",
        findings=[],
        status="unavailable",
        judge_metadata={
            "source_packet_hash": source_packet_hash,
            "unavailable_reason": reason[:600],
        },
    )


def _payload_from_response(ce_response: dict[str, Any]) -> dict[str, Any]:
    structured = ce_response.get("structured_data")
    if isinstance(structured, dict) and structured:
        return structured
    artifact_outputs = ce_response.get("artifact_outputs")
    if isinstance(artifact_outputs, dict):
        judge = artifact_outputs.get("faithfulness_judge")
        if isinstance(judge, dict):
            return {"faithfulness_judge": judge}
    response_text = str(ce_response.get("response") or "").strip()
    if not response_text:
        raise ValueError("Empty CE faithfulness judge response")
    parsed = json.loads(response_text)
    if not isinstance(parsed, dict):
        raise ValueError("CE faithfulness judge response JSON was not an object")
    return parsed


def _normalize_ce_wrapper_status(payload: dict[str, Any]) -> None:
    """Map CE extraction wrapper statuses away from the judge result enum."""

    if "faithfulness_verdict" not in payload:
        return
    status = str(payload.get("status") or "").strip().lower()
    if status in {"completed", "complete", "success", "succeeded", "partial"}:
        payload["status"] = "ok"
