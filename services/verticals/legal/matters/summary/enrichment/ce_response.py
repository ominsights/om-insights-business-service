"""Parse CE response for Legal matter summary enrichment."""

from __future__ import annotations

import json
from typing import Any


def matter_ai_summary_patch_from_ce_response(ce_response: dict[str, Any]) -> dict[str, Any]:
    """Return a validated patch payload from CE structured extraction output."""

    structured = ce_response.get("structured_data")
    if isinstance(structured, dict) and structured.get("matter_ai_summary_patch") is not None:
        payload = structured
    else:
        response_text = str(ce_response.get("response") or "").strip()
        if not response_text:
            raise ValueError("Empty CE matter summary enrichment response")
        try:
            parsed = json.loads(response_text)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid JSON in CE matter summary enrichment response") from exc
        if not isinstance(parsed, dict):
            raise ValueError("CE matter summary enrichment response JSON was not an object")
        payload = parsed

    patch = payload.get("matter_ai_summary_patch")
    if not isinstance(patch, dict):
        degraded_reason = str(payload.get("degraded_reason") or "").strip()
        if str(payload.get("status") or "").strip().lower() == "failed" and degraded_reason:
            raise ValueError(f"CE matter summary enrichment failed: {degraded_reason}")
        raise ValueError("CE response did not include matter_ai_summary_patch")
    if "patch_operations" not in patch or not isinstance(patch.get("patch_operations"), list):
        raise ValueError("matter_ai_summary_patch.patch_operations is required")
    patch.setdefault("warnings", [])
    patch.setdefault("change_log", [])
    patch.setdefault(
        "source_signal_hints",
        {"possible_obligations": [], "readiness_flags": [], "new_issue_candidates": []},
    )
    artifact_outputs = payload.get("artifact_outputs")
    return {
        "status": payload.get("status") or "completed",
        "patch": patch,
        "artifact_outputs": artifact_outputs if isinstance(artifact_outputs, dict) else {},
        "model_metadata": {
            "model_name": ce_response.get("model_name"),
            "token_usage": ce_response.get("token_usage") if isinstance(ce_response.get("token_usage"), dict) else {},
            "tool_slug": "legal_case_summary_enrichment",
        },
    }
