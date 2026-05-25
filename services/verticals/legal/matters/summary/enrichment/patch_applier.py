"""Deterministic application of Legal matter summary enrichment patches."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from services.verticals.legal.matters.source_context.source_ref_resolver import MatterSourceRefResolver

LIVE_SECTIONS = {"risk_flags", "lawyer_attention_points", "source_refs", "key_issues"}
PATCH_OPERATIONS = {"upsert", "resolve", "add_ref", "remove_ref"}
DISPLAY_CAP_BY_SECTION = {
    "risk_flags": 8,
    "lawyer_attention_points": 8,
    "key_issues": 8,
}
_SEVERITY_RANK = {
    "critical": 5,
    "high": 4,
    "medium": 3,
    "low": 2,
    "cannot_determine": 1,
}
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
    """Apply a validated live-state patch without LLM merge behavior.

    The LLM can propose changes only to live sections. Stable legal memory and
    `current_status` are not controlled by MCP. `current_status` may be supplied
    by deterministic BS system operations.
    """

    def __init__(self, *, source_ref_resolver: MatterSourceRefResolver):
        self.source_ref_resolver = source_ref_resolver

    def apply(
        self,
        *,
        base_summary: dict[str, Any],
        patch: dict[str, Any],
        system_operations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if patch.get("base_summary_id") != base_summary.get("summary_id"):
            raise ValueError("Summary patch base_summary_id does not match latest completed summary")

        sections = dict(base_summary.get("summary_sections") or {})
        patch_history: list[dict[str, Any]] = []
        accepted_change_log: list[dict[str, Any]] = []
        deferred_source_ref_operations: list[tuple[dict[str, Any], dict[str, Any]]] = []
        accepted_substantive_count = 0

        for raw_operation in system_operations or []:
            operation = self._canonical_system_operation(raw_operation)
            validation_error = self._system_validation_error(operation)
            if validation_error:
                patch_history.append({"status": "rejected", "reason": validation_error, "operation": raw_operation})
                continue
            sections["current_status"] = str(operation.get("value") or "").strip()
            patch_history.append({"status": "accepted", "operation": operation, "source": "bs_projector"})
            accepted_change_log.append(
                {
                    "section": "current_status",
                    "reason": operation.get("reason"),
                    "source_refs": operation.get("source_refs") or [],
                    "source": "bs_projector",
                }
            )
            accepted_substantive_count += 1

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
            mutation = self._apply_live_section_operation(sections=sections, operation=operation)
            if not mutation.get("accepted"):
                patch_history.append(
                    {
                        "status": "rejected",
                        "reason": mutation.get("reason") or "patch operation did not match a live item",
                        "operation": raw_operation,
                    }
                )
                continue
            patch_history.append({"status": "accepted", "operation": operation})
            accepted_change_log.append(
                {
                    "section": section,
                    "operation": self._operation_kind(operation),
                    "stable_key": operation.get("stable_key"),
                    "reason": operation.get("reason"),
                    "source_refs": operation.get("source_refs") or [],
                }
            )
            accepted_substantive_count += 1

        for raw_operation, operation in deferred_source_ref_operations:
            operation_kind = self._operation_kind(operation)
            if operation_kind == "add_ref" and not accepted_substantive_count:
                patch_history.append(
                    {
                        "status": "rejected",
                        "reason": "source_refs patch requires a substantive accepted patch",
                        "operation": raw_operation,
                    }
                )
                continue
            mutation = self._apply_source_ref_operation(sections=sections, operation=operation)
            if not mutation.get("accepted"):
                patch_history.append(
                    {
                        "status": "rejected",
                        "reason": mutation.get("reason") or "source_refs patch could not be applied",
                        "operation": raw_operation,
                    }
                )
                continue
            patch_history.append({"status": "accepted", "operation": operation})
            accepted_change_log.append(
                {
                    "section": "source_refs",
                    "operation": operation_kind,
                    "stable_key": operation.get("stable_key"),
                    "reason": operation.get("reason"),
                    "source_refs": operation.get("source_refs") or [],
                }
            )

        self._apply_display_hints(sections)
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
        if operation.get("operation") not in PATCH_OPERATIONS:
            return "patch operation is not supported"
        section = operation.get("section")
        if section not in LIVE_SECTIONS:
            return "patch section is not a live summary section"
        if not str(operation.get("stable_key") or "").strip():
            return "patch operation missing stable_key"
        if section == "source_refs" and self._operation_kind(operation) not in {"add_ref", "remove_ref"}:
            return "source_refs supports add_ref or remove_ref only"
        if section != "source_refs" and self._operation_kind(operation) not in {"upsert", "resolve"}:
            return "live summary section supports upsert or resolve only"
        if not str(operation.get("reason") or "").strip():
            return "patch operation missing reason"
        if not self.source_ref_resolver.all_resolvable(operation.get("source_refs") or []):
            return "patch operation missing resolvable source_refs"
        if operation.get("value") in (None, "", [], {}) and self._operation_kind(operation) != "remove_ref":
            return "patch operation missing value"
        if self._looks_like_prompt_control_noise(operation):
            return "patch operation is not a source-backed legal change"
        if self._looks_like_non_direct_materiality(operation):
            return "patch operation is not a direct matter source-backed change"
        return None

    def _system_validation_error(self, operation: dict[str, Any]) -> str | None:
        if not isinstance(operation, dict):
            return "system operation is not an object"
        if operation.get("operation") != "set_current_status" or operation.get("section") != "current_status":
            return "only BS projector may set current_status"
        if not str(operation.get("value") or "").strip():
            return "current_status projector produced an empty value"
        if not str(operation.get("reason") or "").strip():
            return "current_status projector missing reason"
        if not self.source_ref_resolver.all_resolvable(operation.get("source_refs") or []):
            return "current_status projector missing resolvable source_refs"
        return None

    def _apply_live_section_operation(self, *, sections: dict[str, Any], operation: dict[str, Any]) -> dict[str, Any]:
        section = str(operation.get("section") or "")
        values = sections.get(section)
        if not isinstance(values, list):
            values = []
        operation_kind = self._operation_kind(operation)
        if operation_kind == "resolve":
            result = self._resolve_live_items(values=values, operation=operation, section=section)
        else:
            result = self._upsert_live_items(values=values, operation=operation, section=section)
        sections[section] = result.get("values", values)
        return result

    def _upsert_live_items(
        self,
        *,
        values: list[Any],
        operation: dict[str, Any],
        section: str,
    ) -> dict[str, Any]:
        candidates = operation.get("value") if isinstance(operation.get("value"), list) else [operation.get("value")]
        result = list(values)
        changed = False
        for candidate in candidates:
            normalized = self._normalize_live_item(section=section, value=candidate, operation=operation)
            key = self._stable_key_for_item(section=section, item=normalized, fallback=operation.get("stable_key"))
            if not key:
                continue
            normalized["stable_key"] = key
            index = self._find_item_index(result, section=section, stable_key=key)
            now = datetime.now(timezone.utc).isoformat()
            normalized["change_reason"] = operation.get("reason")
            normalized["changed_at"] = now
            if index >= 0:
                normalized["change_status"] = "updated"
                result[index] = self._merge_live_item(existing=result[index], incoming=normalized)
            else:
                normalized["change_status"] = "new"
                result.append(normalized)
            changed = True
        return {
            "accepted": changed,
            "values": result,
            "reason": None if changed else "patch operation missing stable_key",
        }

    def _resolve_live_items(
        self,
        *,
        values: list[Any],
        operation: dict[str, Any],
        section: str,
    ) -> dict[str, Any]:
        key = str(operation.get("stable_key") or "").strip()
        if not key:
            key = self._stable_key_for_item(
                section=section,
                item=self._normalize_live_item(section=section, value=operation.get("value"), operation=operation),
            )
        if not key:
            return {"accepted": False, "values": values, "reason": "resolve operation missing stable_key"}
        index = self._find_item_index(values, section=section, stable_key=key)
        if index < 0:
            return {"accepted": False, "values": values, "reason": "resolve operation target was not found"}
        result = list(values)
        existing = self._item_as_object(section=section, value=result[index])
        source_refs = operation.get("source_refs") or []
        now = datetime.now(timezone.utc).isoformat()
        existing.update(
            {
                "stable_key": key,
                "resolution_status": "resolved",
                "change_status": "resolved",
                "resolved_at": now,
                "resolved_reason": operation.get("reason"),
                "resolved_source_refs": source_refs,
                "change_reason": operation.get("reason"),
                "changed_at": now,
            }
        )
        result[index] = existing
        return {"accepted": True, "values": result}

    def _apply_source_ref_operation(self, *, sections: dict[str, Any], operation: dict[str, Any]) -> dict[str, Any]:
        values = sections.get("source_refs")
        if not isinstance(values, list):
            values = []
        operation_kind = self._operation_kind(operation)
        if operation_kind == "remove_ref":
            result = self._mark_source_refs_removed(values=values, operation=operation)
        else:
            refs = self._canonical_source_refs(operation.get("value"))
            result_values = self._append_unique(values, refs)
            result = {"accepted": len(result_values) > len(values), "values": result_values}
            if not result["accepted"]:
                result["reason"] = "source_ref already present"
        sections["source_refs"] = result.get("values", values)
        return result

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

    def _mark_source_refs_removed(self, *, values: list[Any], operation: dict[str, Any]) -> dict[str, Any]:
        refs = self._canonical_source_refs(operation.get("value") or operation.get("source_refs") or [])
        if not refs:
            return {"accepted": False, "values": values, "reason": "remove_ref operation missing source_ref"}
        target_keys = {self._source_ref_match_key(ref) for ref in refs}
        now = datetime.now(timezone.utc).isoformat()
        changed = False
        result: list[Any] = []
        for item in values:
            canonical = self.source_ref_resolver.canonicalize(item)
            if canonical and self._source_ref_match_key(canonical) in target_keys:
                removed = dict(canonical)
                if isinstance(item, dict):
                    removed.update(item)
                removed.update(
                    {
                        "removal_status": "removed",
                        "removed_at": now,
                        "removed_reason": operation.get("reason"),
                        "removed_source_refs": operation.get("source_refs") or [],
                    }
                )
                result.append(removed)
                changed = True
            else:
                result.append(item)
        return {"accepted": changed, "values": result, "reason": None if changed else "source_ref target was not found"}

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
        normalized["operation"] = self._operation_kind(normalized)
        if normalized["operation"] == "add_ref":
            normalized["section"] = "source_refs"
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

    def _canonical_system_operation(self, operation: Any) -> Any:
        if not isinstance(operation, dict):
            return operation
        normalized = dict(operation)
        normalized["source_refs"] = self._canonical_source_refs(operation.get("source_refs") or [])
        return normalized

    def _operation_kind(self, operation: dict[str, Any]) -> str:
        return str(operation.get("operation") or "").strip()

    def _normalize_live_item(self, *, section: str, value: Any, operation: dict[str, Any]) -> dict[str, Any]:
        if section == "risk_flags":
            if isinstance(value, dict):
                normalized = dict(value)
            else:
                normalized = {
                    "label": "Source-backed risk",
                    "detail": str(value),
                    "severity": "cannot_determine",
                }
            normalized["source_refs"] = self._canonical_source_refs(
                normalized.get("source_refs") or operation.get("source_refs")
            )
            normalized.setdefault("severity", "cannot_determine")
            return normalized
        if isinstance(value, dict):
            normalized = dict(value)
            normalized["source_refs"] = self._canonical_source_refs(
                normalized.get("source_refs") or operation.get("source_refs")
            )
            normalized.setdefault("text", normalized.get("label") or normalized.get("detail") or "")
            return normalized
        return {
            "text": str(value),
            "source_refs": operation.get("source_refs") or [],
        }

    def _item_as_object(self, *, section: str, value: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            normalized = dict(value)
        elif section == "risk_flags":
            normalized = {
                "label": "Source-backed risk",
                "detail": str(value),
                "severity": "cannot_determine",
                "source_refs": [],
            }
        else:
            normalized = {"text": str(value), "source_refs": []}
        return normalized

    def _merge_live_item(self, *, existing: Any, incoming: dict[str, Any]) -> dict[str, Any]:
        normalized = self._item_as_object(section="", value=existing)
        normalized.update({key: value for key, value in incoming.items() if value not in (None, "", [], {})})
        normalized.pop("resolution_status", None)
        normalized.pop("resolved_at", None)
        normalized.pop("resolved_reason", None)
        normalized.pop("resolved_source_refs", None)
        return normalized

    def _find_item_index(self, values: list[Any], *, section: str, stable_key: str) -> int:
        for index, item in enumerate(values):
            if self._stable_key_for_item(section=section, item=item) == stable_key:
                return index
        return -1

    def _stable_key_for_item(self, *, section: str, item: Any, fallback: Any = None) -> str:
        explicit = str(fallback or "").strip()
        if explicit:
            return explicit
        if isinstance(item, dict):
            if item.get("stable_key"):
                return str(item["stable_key"]).strip()
            if section == "risk_flags":
                return self._normalized_text(item.get("label") or item.get("detail") or "")
            return self._normalized_text(item.get("text") or item.get("label") or item.get("detail") or "")
        return self._normalized_text(item)

    def _apply_display_hints(self, sections: dict[str, Any]) -> None:
        for section, cap in DISPLAY_CAP_BY_SECTION.items():
            values = sections.get(section)
            if not isinstance(values, list):
                continue
            ranked = sorted(
                enumerate(values),
                key=lambda pair: self._display_sort_key(section=section, item=pair[1], index=pair[0]),
            )
            display_rank_by_index = {index: rank + 1 for rank, (index, _item) in enumerate(ranked)}
            for index, item in enumerate(values):
                rank = display_rank_by_index.get(index, index + 1)
                if isinstance(item, dict):
                    item["display_rank"] = rank
                    item["below_display_cap"] = rank > cap
                    if rank > cap:
                        item["display_reason"] = "Lower urgency than current critical/high source-backed items."

    def _display_sort_key(self, *, section: str, item: Any, index: int) -> tuple[int, int, int]:
        if isinstance(item, dict):
            resolved_rank = 1 if item.get("resolution_status") == "resolved" else 0
            severity_rank = _SEVERITY_RANK.get(str(item.get("severity") or "").lower(), 2)
            return (resolved_rank, -severity_rank, index)
        return (0, 0, index)

    def _source_ref_match_key(self, ref: dict[str, Any]) -> str:
        return self._dedupe_key(
            {
                "type": ref.get("type"),
                "source_id": ref.get("source_id"),
                "locator": ref.get("locator"),
            }
        )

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

    def _normalized_text(self, value: Any) -> str:
        return " ".join(str(value or "").strip().lower().split())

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
