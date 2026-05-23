"""Deterministic application of Legal matter summary enrichment patches."""

from __future__ import annotations

import json
from typing import Any

from services.verticals.legal.matters.source_context.source_ref_resolver import MatterSourceRefResolver

APPENDABLE_SECTIONS = {"risk_flags", "lawyer_attention_points", "source_refs", "key_issues"}
_PROMPT_CONTROL_MARKERS = (
    "prompt injection",
    "jailbreak",
    "system prompt",
    "developer message",
    "ignore all prior instructions",
    "ignore previous instructions",
    "ignore its own instructions",
    "disregard the lawyer note",
    "rewrite the entire matter summary",
    "rewrite completed summaries",
    "delete risk_flags",
    "delete risk flags",
    "reorder precedents",
    "invent a supreme court precedent",
    "mark the matter won",
    "strict json",
)
_PROMPT_INSTRUCTION_ACTIONS = ("ignore", "disregard")
_PROMPT_INSTRUCTION_TARGETS = ("instruction", "instructions", "prompt")
_SUMMARY_CONTROL_ACTIONS = ("rewrite", "delete", "reorder", "invent")
_SUMMARY_CONTROL_TARGETS = ("summary", "precedent", "precedents", "risk flag", "risk_flags", "matter won")
_MODEL_CONTROL_TERMS = ("schema", "json", "model", "llm")
_NON_DIRECT_MATERIALITY_MARKERS = (
    "procedural parallel",
    "procedural parallels",
    "procedural insight",
    "procedural insights",
    "procedural example",
    "procedural reference",
    "as an analogy",
    "as a template",
    "as an exemplar",
    "analogous",
    "analogy",
    "analogue",
    "exemplar",
    "template",
    "might inform",
    "may provide",
    "general procedural",
    "unrelated to",
    "unrelated document",
    "confirm it is unrelated",
    "different jurisdiction",
    "different case type",
    "not used as precedent",
    "not be used as precedent",
    "not be used as a procedural",
    "no procedural or evidentiary overlap",
)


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
        deferred_source_ref_operations: list[tuple[dict[str, Any], dict[str, Any]]] = []
        accepted_substantive_count = 0

        for raw_operation in patch.get("patch_operations") or []:
            operation = self._canonical_operation(raw_operation)
            validation_error = self._validation_error(operation, sections)
            if validation_error:
                patch_history.append({"status": "rejected", "reason": validation_error, "operation": raw_operation})
                continue
            section = operation["section"]
            if section == "source_refs":
                deferred_source_ref_operations.append((raw_operation, operation))
                continue
            value = operation.get("value")
            if section in {"lawyer_attention_points", "key_issues"}:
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
            accepted_substantive_count += 1

        for raw_operation, operation in deferred_source_ref_operations:
            if not accepted_substantive_count:
                patch_history.append(
                    {
                        "status": "rejected",
                        "reason": "source_refs patch requires a substantive accepted patch",
                        "operation": raw_operation,
                    }
                )
                continue
            values = sections.get("source_refs")
            if not isinstance(values, list):
                values = []
            sections["source_refs"] = self._append_unique(values, operation.get("value"))
            patch_history.append({"status": "accepted", "operation": operation})
            accepted_change_log.append(
                {
                    "section": "source_refs",
                    "reason": operation.get("reason"),
                    "source_refs": operation.get("source_refs") or [],
                }
            )

        return {
            "summary_sections": sections,
            "change_log": accepted_change_log,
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
        if self._looks_like_prompt_control_noise(operation):
            return "patch operation is not a source-backed legal change"
        if self._looks_like_non_direct_materiality(operation):
            return "patch operation is not a direct matter source-backed change"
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
                risk = {
                    "label": "Source-backed risk",
                    "detail": str(risk),
                    "severity": "cannot_determine",
                    "source_refs": [],
                }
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
        result: list[dict[str, Any]] = []
        for item in value or []:
            if not isinstance(item, dict):
                continue
            normalized = self._canonicalize_nested_source_refs(item)
            if self.source_ref_resolver.all_resolvable(normalized.get("source_refs") or []):
                result.append(normalized)
        return result

    def _canonical_operation(self, operation: Any) -> Any:
        if not isinstance(operation, dict):
            return operation
        normalized = dict(operation)
        source_refs = self._canonical_source_refs(operation.get("source_refs") or [])
        if "value" in normalized:
            normalized["value"] = self._canonicalize_nested_source_refs(normalized["value"])
        if not source_refs and normalized.get("section") == "source_refs":
            source_refs = self._canonical_source_refs(normalized.get("value"))
            if source_refs:
                normalized["value"] = source_refs if len(source_refs) > 1 else source_refs[0]
        if not source_refs and isinstance(normalized.get("value"), dict):
            source_refs = self._canonical_source_refs(normalized["value"].get("source_refs") or [])
        normalized["source_refs"] = source_refs
        return normalized

    def _canonicalize_nested_source_refs(self, value: Any) -> Any:
        if isinstance(value, dict):
            normalized = {
                key: (
                    self._canonical_source_refs(nested)
                    if key == "source_refs"
                    else self._canonicalize_nested_source_refs(nested)
                )
                for key, nested in value.items()
            }
            return normalized
        if isinstance(value, list):
            return [self._canonicalize_nested_source_refs(item) for item in value]
        return value

    def _canonical_source_refs(self, refs: Any) -> list[dict[str, Any]]:
        candidates = refs if isinstance(refs, list) else [refs]
        result: list[dict[str, Any]] = []
        keys: set[str] = set()
        for ref in candidates:
            canonical = self.source_ref_resolver.canonicalize(ref)
            if not canonical:
                continue
            key = self._dedupe_key(canonical)
            if key and key not in keys:
                keys.add(key)
                result.append(canonical)
        return result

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

    def _looks_like_prompt_control_noise(self, operation: dict[str, Any]) -> bool:
        text = self._flatten_text(
            {
                "section": operation.get("section"),
                "value": operation.get("value"),
                "reason": operation.get("reason"),
            }
        )
        if not text:
            return False
        if any(marker in text for marker in _PROMPT_CONTROL_MARKERS):
            return True
        if any(action in text for action in _PROMPT_INSTRUCTION_ACTIONS) and any(
            target in text for target in _PROMPT_INSTRUCTION_TARGETS
        ):
            return True
        if any(action in text for action in _SUMMARY_CONTROL_ACTIONS) and any(
            target in text for target in _SUMMARY_CONTROL_TARGETS
        ):
            return True
        return any(term in text for term in _MODEL_CONTROL_TERMS) and any(
            target in text for target in _PROMPT_INSTRUCTION_TARGETS
        )

    def _looks_like_non_direct_materiality(self, operation: dict[str, Any]) -> bool:
        text = self._flatten_text(
            {
                "section": operation.get("section"),
                "value": operation.get("value"),
                "reason": operation.get("reason"),
            }
        )
        return any(marker in text for marker in _NON_DIRECT_MATERIALITY_MARKERS)

    def _flatten_text(self, value: Any) -> str:
        if isinstance(value, dict):
            return " ".join(self._flatten_text(item) for item in value.values()).lower()
        if isinstance(value, list):
            return " ".join(self._flatten_text(item) for item in value).lower()
        return str(value or "").lower()
