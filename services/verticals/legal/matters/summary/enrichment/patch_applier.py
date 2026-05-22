"""Deterministic application of Legal matter summary enrichment patches."""

from __future__ import annotations

import json
from typing import Any

from services.verticals.legal.matters.source_context.source_ref_resolver import MatterSourceRefResolver

APPENDABLE_SECTIONS = {"risk_flags", "lawyer_attention_points", "source_refs", "key_issues"}


class LegalMatterSummaryPatchApplier:
    """Apply a validated append-only summary patch without LLM merge behavior."""

    def __init__(self, *, source_ref_resolver: MatterSourceRefResolver):
        self.source_ref_resolver = source_ref_resolver

    def apply(self, *, base_summary: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        if patch.get("base_summary_id") != base_summary.get("summary_id"):
            raise ValueError("Summary patch base_summary_id does not match latest completed summary")

        sections = dict(base_summary.get("summary_sections") or {})
        patch_history: list[dict[str, Any]] = []
        accepted_change_log: list[dict[str, Any]] = []

        for operation in patch.get("patch_operations") or []:
            validation_error = self._validation_error(operation, sections)
            if validation_error:
                patch_history.append({"status": "rejected", "reason": validation_error, "operation": operation})
                continue
            section = operation["section"]
            value = operation.get("value")
            if section in {"lawyer_attention_points", "source_refs", "key_issues"}:
                values = sections.get(section)
                if not isinstance(values, list):
                    values = []
                values = self._append_unique(values, value)
                sections[section] = values
            elif section == "risk_flags":
                values = sections.get(section)
                if not isinstance(values, list):
                    values = []
                values = self._append_unique_risk(values, value)
                sections[section] = values
            patch_history.append({"status": "accepted", "operation": operation})
            accepted_change_log.append(
                {
                    "section": section,
                    "reason": operation.get("reason"),
                    "source_refs": operation.get("source_refs") or [],
                }
            )

        return {
            "summary_sections": sections,
            "change_log": accepted_change_log or [item for item in patch.get("change_log") or [] if isinstance(item, dict)],
            "patch_history": patch_history,
            "warnings": [item for item in patch.get("warnings") or [] if isinstance(item, dict)],
            "source_signal_hints": self._source_signal_hints(patch.get("source_signal_hints")),
            "accepted_count": len([item for item in patch_history if item.get("status") == "accepted"]),
            "rejected_count": len([item for item in patch_history if item.get("status") == "rejected"]),
        }

    def _validation_error(self, operation: dict[str, Any], sections: dict[str, Any]) -> str | None:
        if not isinstance(operation, dict):
            return "patch operation is not an object"
        if operation.get("operation") != "append":
            return "only append operations are supported"
        section = operation.get("section")
        if section not in APPENDABLE_SECTIONS:
            return "patch section is not appendable"
        if not str(operation.get("reason") or "").strip():
            return "patch operation missing reason"
        if not self.source_ref_resolver.all_resolvable(operation.get("source_refs") or []):
            return "patch operation missing resolvable source_refs"
        if operation.get("value") in (None, "", [], {}):
            return "patch operation missing value"
        return None

    def _append_unique(self, values: list[Any], value: Any) -> list[Any]:
        candidates = value if isinstance(value, list) else [value]
        result = list(values)
        keys = {self._dedupe_key(item) for item in result}
        for candidate in candidates:
            key = self._dedupe_key(candidate)
            if key and key not in keys:
                keys.add(key)
                result.append(candidate)
        return result

    def _append_unique_risk(self, values: list[Any], value: Any) -> list[Any]:
        risks = value if isinstance(value, list) else [value]
        result = [item for item in values if isinstance(item, dict)]
        keys = {self._risk_key(item) for item in result}
        for risk in risks:
            if not isinstance(risk, dict):
                risk = {"label": "Source-backed risk", "detail": str(risk), "severity": "cannot_determine", "source_refs": []}
            key = self._risk_key(risk)
            if key not in keys:
                keys.add(key)
                result.append(risk)
        return result

    def _source_signal_hints(self, value: Any) -> dict[str, Any]:
        hints = value if isinstance(value, dict) else {}
        return {
            "possible_obligations": self._valid_hint_items(hints.get("possible_obligations")),
            "readiness_flags": self._valid_hint_items(hints.get("readiness_flags")),
            "new_issue_candidates": self._valid_hint_items(hints.get("new_issue_candidates")),
        }

    def _valid_hint_items(self, value: Any) -> list[dict[str, Any]]:
        return [
            item
            for item in value or []
            if isinstance(item, dict) and self.source_ref_resolver.all_resolvable(item.get("source_refs") or [])
        ]

    def _risk_key(self, value: dict[str, Any]) -> str:
        refs = value.get("source_refs") if isinstance(value.get("source_refs"), list) else []
        return self._dedupe_key(
            {
                "label": value.get("label"),
                "detail": value.get("detail"),
                "source_refs": refs,
            }
        )

    def _dedupe_key(self, value: Any) -> str:
        try:
            return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).strip().lower()
        except TypeError:
            return str(value).strip().lower()
