"""Strict parser for matter-level obligation review CE responses."""

from __future__ import annotations

import json
from typing import Any


def parse_obligation_review_ce_response(ce_response: dict[str, Any]) -> dict[str, Any]:
    """Return strict structured extraction output or a failed result."""

    if ce_response.get("status") == "failed":
        return {
            "status": "failed",
            "degradation_level": "full",
            "degraded_reason": ce_response.get("degraded_reason") or "Source review failed",
            "candidates": [],
        }
    structured = ce_response.get("structured_data")
    if isinstance(structured, dict) and ("candidates" in structured or structured.get("status") == "failed"):
        return structured
    response_text = str(ce_response.get("response") or "").strip()
    if not response_text:
        return {
            "status": "failed",
            "degradation_level": "full",
            "degraded_reason": "No source review response was returned",
            "candidates": [],
        }
    try:
        parsed = json.loads(response_text)
    except (TypeError, json.JSONDecodeError):
        return {
            "status": "failed",
            "degradation_level": "full",
            "degraded_reason": "Source review returned an invalid structured result",
            "candidates": [],
        }
    if not isinstance(parsed, dict):
        return {
            "status": "failed",
            "degradation_level": "full",
            "degraded_reason": "Source review result was not an object",
            "candidates": [],
        }
    return parsed

