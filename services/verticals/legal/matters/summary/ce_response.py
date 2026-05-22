"""Context Engine response parsing for Legal matter AI summaries.

This file is the inbound CE contract for the summary workflow. It accepts only
the fields the Legal repository can persist safely and turns malformed CE output
into a clear `ValueError` for the worker to record as a failed summary row.
"""

from __future__ import annotations

import json
from typing import Any

from services.verticals.legal.matters.summary.constants import MATTER_AI_SUMMARY_TOOL
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryCEResponseMixin(LegalMatterAISummaryHostContract):
    """Parse and validate CE summary output before persistence."""

    def _matter_ai_summary_from_ce_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        """Normalize CE output into repository-ready summary fields.

        CE may return either structured data or a raw JSON response string. This
        method accepts both shapes, but it requires `matter_ai_summary` and a
        non-empty `summary_sections` object because those are the minimum product
        value the persisted summary promises.
        """
        structured = ce_response.get("structured_data")
        if isinstance(structured, dict) and structured.get("matter_ai_summary") is not None:
            payload = structured
        else:
            response_text = str(ce_response.get("response") or "").strip()
            if not response_text:
                raise ValueError("Empty CE matter summary response")
            try:
                parsed = json.loads(response_text)
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("Invalid JSON in CE matter summary response") from exc
            if not isinstance(parsed, dict):
                raise ValueError("CE matter summary response JSON was not an object")
            payload = parsed

        matter_ai_summary = payload.get("matter_ai_summary")
        if not isinstance(matter_ai_summary, dict):
            raise ValueError("CE response did not include matter_ai_summary")
        summary_sections = matter_ai_summary.get("summary_sections")
        if not isinstance(summary_sections, dict) or not summary_sections:
            raise ValueError("matter_ai_summary.summary_sections is required")
        research_results = matter_ai_summary.get("research_results")
        if not isinstance(research_results, dict):
            research_results = (
                payload.get("research_results") if isinstance(payload.get("research_results"), dict) else {}
            )
        warnings = matter_ai_summary.get("warnings")
        if not isinstance(warnings, list):
            warnings = payload.get("warnings") if isinstance(payload.get("warnings"), list) else []
        token_usage = ce_response.get("token_usage") if isinstance(ce_response.get("token_usage"), dict) else {}
        return {
            "summary_sections": summary_sections,
            "research_results": research_results,
            "warnings": [warning for warning in warnings if isinstance(warning, dict)],
            "model_metadata": {
                "model_name": ce_response.get("model_name"),
                "token_usage": token_usage,
                "tool_slug": MATTER_AI_SUMMARY_TOOL,
            },
        }
