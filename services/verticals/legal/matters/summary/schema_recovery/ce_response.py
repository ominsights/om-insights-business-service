"""Parse the repair-only MCP tool response for Legal summaries."""

from __future__ import annotations

import json
from typing import Any


def parse_schema_repair_response(ce_response: dict[str, Any]) -> dict[str, Any] | None:
    """Return repaired structured data, or `None` for unrecoverable output."""

    payload = _payload_from_response(ce_response)
    if not isinstance(payload, dict):
        return None
    if "schema_repair" in payload and isinstance(payload["schema_repair"], dict):
        payload = payload["schema_repair"]
    if payload.get("repair_status") == "unrecoverable":
        return None
    matter_ai_summary = payload.get("matter_ai_summary")
    if not isinstance(matter_ai_summary, dict):
        return None
    return {"matter_ai_summary": matter_ai_summary}


def _payload_from_response(ce_response: dict[str, Any]) -> dict[str, Any] | None:
    structured = ce_response.get("structured_data")
    if isinstance(structured, dict) and structured:
        return structured
    artifact_outputs = ce_response.get("artifact_outputs")
    if isinstance(artifact_outputs, dict) and isinstance(artifact_outputs.get("schema_repair"), dict):
        return {"schema_repair": artifact_outputs["schema_repair"]}
    response_text = str(ce_response.get("response") or "").strip()
    if not response_text:
        return None
    try:
        parsed = json.loads(response_text)
    except (TypeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None
