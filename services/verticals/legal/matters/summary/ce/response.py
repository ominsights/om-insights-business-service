"""Context Engine response parsing for Legal matter AI summaries.

This file is the inbound CE contract for the summary workflow. It accepts only
the fields the Legal repository can persist safely and turns malformed CE output
into typed diagnostics for bounded recovery. Schema recovery may reshape a
useful envelope, but legal meaning still comes only from the summary tool output.
"""

from __future__ import annotations

import json
from typing import Any

from services.verticals.legal.matters.summary.constants import MATTER_AI_SUMMARY_TOOL
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.matters.summary.schema_recovery.diagnostics import (
    LegalMatterSummarySchemaError,
)


class LegalMatterAISummaryCEResponseMixin(LegalMatterAISummaryHostContract):
    """Parse and validate CE summary output before persistence."""

    def _matter_ai_summary_from_ce_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        """Normalize CE output into repository-ready summary fields.

        CE may return either structured data or a raw JSON response string. This
        method accepts both shapes, but it requires `matter_ai_summary` and a
        useful `summary_sections` object. Rich sections are optional because a
        partial, source-backed brief is more valuable than a failed run; empty
        placeholders are still rejected because they create false trust.
        """
        structured = ce_response.get("structured_data")
        if isinstance(structured, dict) and structured.get("matter_ai_summary") is not None:
            payload = structured
        else:
            if isinstance(structured, dict) and str(structured.get("status") or "").strip().lower() == "failed":
                raise LegalMatterSummarySchemaError(
                    "tool_status_failed",
                    "CE matter summary tool returned failed status",
                    ce_response=ce_response,
                    raw_payload=structured,
                )
            response_text = str(ce_response.get("response") or "").strip()
            if not response_text:
                raise LegalMatterSummarySchemaError(
                    "empty_response",
                    "Empty CE matter summary response",
                    ce_response=ce_response,
                    raw_payload=structured,
                )
            try:
                parsed = json.loads(response_text)
            except (TypeError, json.JSONDecodeError) as exc:
                raise LegalMatterSummarySchemaError(
                    "invalid_json",
                    "Invalid JSON in CE matter summary response",
                    ce_response=ce_response,
                    raw_payload=response_text,
                ) from exc
            if not isinstance(parsed, dict):
                raise LegalMatterSummarySchemaError(
                    "unsupported_envelope",
                    "CE matter summary response JSON was not an object",
                    ce_response=ce_response,
                    raw_payload=parsed,
                )
            payload = parsed

        matter_ai_summary = payload.get("matter_ai_summary")
        if not isinstance(matter_ai_summary, dict):
            raise LegalMatterSummarySchemaError(
                "missing_matter_ai_summary",
                "CE response did not include matter_ai_summary",
                ce_response=ce_response,
                raw_payload=payload,
            )
        summary_sections = matter_ai_summary.get("summary_sections")
        if not isinstance(summary_sections, dict):
            raise LegalMatterSummarySchemaError(
                "wrong_summary_sections_type",
                "matter_ai_summary.summary_sections is required",
                ce_response=ce_response,
                raw_payload=payload,
            )
        if not summary_sections:
            raise LegalMatterSummarySchemaError(
                "empty_summary_sections",
                "matter_ai_summary.summary_sections is required",
                ce_response=ce_response,
                raw_payload=payload,
            )
        if not self._has_useful_summary_content(summary_sections):
            raise LegalMatterSummarySchemaError(
                "unrelated_or_unusable_content",
                "matter_ai_summary.summary_sections did not include useful matter-specific content",
                ce_response=ce_response,
                raw_payload=payload,
            )
        research_results = matter_ai_summary.get("research_results")
        if not isinstance(research_results, dict):
            artifact_outputs = payload.get("artifact_outputs")
            artifact_research = artifact_outputs.get("research_results") if isinstance(artifact_outputs, dict) else None
            if isinstance(artifact_research, dict):
                research_results = artifact_research
            elif isinstance(payload.get("research_results"), dict):
                research_results = payload["research_results"]
            else:
                research_results = {}
        research_manifest = matter_ai_summary.get("research_manifest")
        if not isinstance(research_manifest, dict):
            artifact_outputs = payload.get("artifact_outputs")
            artifact_manifest = (
                artifact_outputs.get("research_manifest") if isinstance(artifact_outputs, dict) else None
            )
            if isinstance(artifact_manifest, dict):
                research_manifest = artifact_manifest
            elif isinstance(payload.get("research_manifest"), dict):
                research_manifest = payload["research_manifest"]
            else:
                research_manifest = {}
        brief_change_summary = matter_ai_summary.get("brief_change_summary")
        if not isinstance(brief_change_summary, dict):
            brief_change_summary = (
                payload.get("brief_change_summary") if isinstance(payload.get("brief_change_summary"), dict) else {}
            )
        warnings = matter_ai_summary.get("warnings")
        if not isinstance(warnings, list):
            warnings = payload.get("warnings") if isinstance(payload.get("warnings"), list) else []
        summary_sections, warnings = self._normalize_summary_sections(summary_sections, warnings)
        token_usage = ce_response.get("token_usage") if isinstance(ce_response.get("token_usage"), dict) else {}
        return {
            "summary_sections": summary_sections,
            "research_results": research_results,
            "research_manifest": research_manifest,
            "brief_change_summary": brief_change_summary,
            "warnings": [warning for warning in warnings if isinstance(warning, dict)],
            "model_metadata": {
                "model_name": ce_response.get("model_name"),
                "token_usage": token_usage,
                "tool_slug": MATTER_AI_SUMMARY_TOOL,
            },
        }

    def _normalize_summary_sections(
        self,
        summary_sections: dict[str, Any],
        warnings: list[Any],
    ) -> tuple[dict[str, Any], list[Any]]:
        """Keep persisted Legal summary risk flags source-backed.

        The LLM may correctly notice that evidence is missing, but a source-less
        item in `risk_flags` reads like a sourced legal risk to lawyers. Keep
        those gaps as attention/warning material instead of pretending they are
        source-backed risk findings.
        """
        sections = dict(summary_sections)
        risk_flags = sections.get("risk_flags")
        if not isinstance(risk_flags, list):
            return sections, warnings

        kept_risks: list[Any] = []
        moved_count = 0
        attention_points = sections.get("lawyer_attention_points")
        if not isinstance(attention_points, list):
            attention_points = []
        else:
            attention_points = list(attention_points)

        for risk in risk_flags:
            if not isinstance(risk, dict):
                kept_risks.append(risk)
                continue
            refs = [str(ref).strip() for ref in risk.get("source_refs") or [] if str(ref).strip()]
            if refs:
                kept_risk = dict(risk)
                kept_risk["source_refs"] = refs
                kept_risks.append(kept_risk)
                continue

            moved_count += 1
            detail = str(risk.get("detail") or risk.get("label") or "").strip()
            if detail:
                point = f"Verify source evidence before relying on this risk assessment: {detail}"
                if point not in attention_points:
                    attention_points.append(point)

        if moved_count:
            sections["risk_flags"] = kept_risks
            sections["lawyer_attention_points"] = attention_points[:10]
            next_warnings = list(warnings)
            next_warnings.append(
                {
                    "code": "LEGAL_SUMMARY_UNSOURCED_RISK_MOVED",
                    "message": (
                        "One or more source-less risk flags were moved to lawyer attention points "
                        "so persisted risk_flags stay source-backed."
                    ),
                    "severity": "warning",
                    "moved_count": moved_count,
                }
            )
            return sections, next_warnings
        return sections, warnings

    def _has_useful_summary_content(self, summary_sections: dict[str, Any]) -> bool:
        """Whether the brief contains enough lawyer-facing value to persist.

        This is intentionally a Business Service product gate, not MCP logic.
        MCP validates schema shape generically; BS decides that at least one core
        section must contain real matter-specific text before a summary can
        become durable.
        """

        for key in ("one_line_takeaway", "case_overview", "current_status", "client_position"):
            if self._summary_text_is_useful(summary_sections.get(key)):
                return True
        for key in ("key_issues", "lawyer_attention_points"):
            if self._summary_collection_has_useful_text(summary_sections.get(key)):
                return True
        return False

    def _summary_collection_has_useful_text(self, value: Any) -> bool:
        if isinstance(value, list):
            return any(self._summary_text_is_useful(item) for item in value)
        if isinstance(value, dict):
            return any(self._summary_text_is_useful(item) for item in value.values())
        return self._summary_text_is_useful(value)

    @staticmethod
    def _summary_text_is_useful(value: Any) -> bool:
        if isinstance(value, dict):
            value = " ".join(str(item) for item in value.values())
        if not isinstance(value, str):
            return False
        normalized = " ".join(value.split()).lower()
        if len(normalized) < 12:
            return False
        low_value_exact = {
            "unknown",
            "not available",
            "no information available",
            "could not determine",
            "cannot determine",
            "insufficient information",
            "not enough information",
        }
        low_value_prefixes = (
            "as an ai",
            "i cannot",
            "i can't",
            "sorry",
            "could not determine",
            "cannot determine",
            "unable to determine",
            "unable to provide",
            "not enough information",
            "insufficient information",
            "no information available",
            "no source-backed",
            "an error occurred",
            "failed to generate",
            "tool failed",
        )
        if normalized in low_value_exact:
            return False
        return not any(normalized.startswith(phrase) for phrase in low_value_prefixes)
