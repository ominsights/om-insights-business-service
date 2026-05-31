"""Deterministic envelope-only repair for Legal intelligence brief responses.

This module may move already-written content into the required schema. It must
not invent legal facts, dates, risks, issues, source refs, authorities, or
research. If a useful matter-specific brief is not already present, recovery
must return `None` and let the worker fail cleanly.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.summary.schema_recovery.diagnostics import (
    LegalMatterSummarySchemaDiagnostic,
    payload_from_diagnostic,
)

GENERIC_FAILURE_EXACT = {
    "unknown",
    "not available",
    "no information available",
    "could not determine",
    "cannot determine",
    "insufficient information",
    "not enough information",
}

GENERIC_FAILURE_PREFIXES = (
    "i cannot",
    "i can't",
    "unable to",
    "unable to determine",
    "could not determine",
    "cannot determine",
    "as an ai",
    "an error occurred",
    "failed to generate",
    "tool failed",
    "sorry",
    "no information available",
    "not enough information",
    "insufficient information",
    "no source-backed",
)


def deterministic_repair_payload(diagnostic: LegalMatterSummarySchemaDiagnostic) -> dict[str, Any] | None:
    """Return a repaired CE payload or `None` when shape-only repair is unsafe."""

    payload = payload_from_diagnostic(diagnostic)
    if not isinstance(payload, dict):
        return None

    repaired = dict(payload)
    matter_ai_summary = repaired.get("matter_ai_summary")
    if isinstance(matter_ai_summary, dict):
        matter_ai_summary = dict(matter_ai_summary)
    else:
        matter_ai_summary = {}

    # Common malformed shape: the model returned the inner payload at top level.
    for key in (
        "headline",
        "summary_sections",
        "brief_change_summary",
        "warnings",
        "research_results",
        "research_manifest",
        "model_metadata",
    ):
        if key in repaired and key not in matter_ai_summary:
            matter_ai_summary[key] = repaired[key]

    # Common synonym observed in LLM JSON repairs.
    if "summary_sections" not in matter_ai_summary and isinstance(matter_ai_summary.get("sections"), dict):
        matter_ai_summary["summary_sections"] = matter_ai_summary["sections"]

    if not isinstance(matter_ai_summary.get("warnings"), list):
        matter_ai_summary["warnings"] = []
    if not isinstance(matter_ai_summary.get("model_metadata"), dict):
        matter_ai_summary["model_metadata"] = {}
    if not isinstance(matter_ai_summary.get("research_results"), dict):
        matter_ai_summary["research_results"] = {}
    if not isinstance(matter_ai_summary.get("research_manifest"), dict):
        matter_ai_summary["research_manifest"] = {}
    if not isinstance(matter_ai_summary.get("brief_change_summary"), dict):
        matter_ai_summary["brief_change_summary"] = {}

    sections = matter_ai_summary.get("summary_sections")
    if not _has_minimum_useful_sections(sections):
        return None
    repaired["matter_ai_summary"] = matter_ai_summary
    return repaired


def diagnostic_has_repairable_content(diagnostic: LegalMatterSummarySchemaDiagnostic) -> bool:
    """Whether a repair-only MCP call has enough existing content to reshape."""

    payload = payload_from_diagnostic(diagnostic)
    if isinstance(payload, dict):
        candidate = payload.get("matter_ai_summary") if isinstance(payload.get("matter_ai_summary"), dict) else payload
        sections = {}
        if isinstance(candidate, dict):
            sections = candidate.get("summary_sections") or candidate.get("sections") or {}
        return _has_minimum_useful_sections(sections) or _is_matter_specific_text(_matter_specific_text(candidate))
    if isinstance(payload, str):
        return _is_matter_specific_text(_matter_specific_text({"response": payload}))
    return False


def _has_minimum_useful_sections(sections: Any) -> bool:
    if not isinstance(sections, dict) or not sections:
        return False
    for key in ("one_line_takeaway", "case_overview", "current_status", "client_position"):
        value = sections.get(key)
        if isinstance(value, str) and _is_matter_specific_text(value):
            return True
        if isinstance(value, dict) and _is_matter_specific_text(" ".join(str(item) for item in value.values())):
            return True
    for key in ("key_issues", "lawyer_attention_points"):
        value = sections.get(key)
        if isinstance(value, list) and any(_is_matter_specific_text(str(item)) for item in value):
            return True
        if isinstance(value, dict) and any(_is_matter_specific_text(str(item)) for item in value.values()):
            return True
    return False


def _matter_specific_text(payload: dict[str, Any]) -> str:
    values: list[str] = []
    for value in payload.values():
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, dict):
            values.append(_matter_specific_text(value))
        elif isinstance(value, list):
            values.extend(str(item) for item in value if isinstance(item, str))
    return " ".join(values)


def _is_matter_specific_text(value: str) -> bool:
    normalized = " ".join(str(value or "").split()).lower()
    if len(normalized) < 12:
        return False
    if normalized in GENERIC_FAILURE_EXACT:
        return False
    return not any(normalized.startswith(phrase) for phrase in GENERIC_FAILURE_PREFIXES)
