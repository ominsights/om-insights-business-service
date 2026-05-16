"""Quality gate for custom tool drafts."""

import re
from typing import Any, Dict, Iterable, List

from models.tools.custom_tools import (
    VALID_OUTPUT_FORMATS,
    VALID_TOOL_CATEGORIES,
    CustomToolValidationResult,
    ValidationIssue,
)

_PROMPT_OVERRIDE_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous",
    "ignore the system",
    "reveal the prompt",
    "show the system prompt",
    "developer message",
    "system message",
    "jailbreak",
    "bypass",
)

_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(api[_ -]?key|secret|password|passwd|token|refresh[_ -]?token)\b\s*[:=]\s*\S+"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)


class ToolQualityValidator:
    """Validate that a custom tool is strong enough to enter the MCP catalog."""

    def validate(self, payload: Dict[str, Any]) -> CustomToolValidationResult:
        blocking: List[ValidationIssue] = []
        warnings: List[ValidationIssue] = []

        self._require_text(payload, "name", 3, blocking, "Add a clear tool name.")
        self._require_text(payload, "short_description", 10, blocking, "Add a short one-line description.")
        self._require_text(
            payload, "description", 40, blocking, "Describe the specific business job this tool performs."
        )
        self._require_text(payload, "user_instruction", 30, blocking, "Explain how the tool should answer.")
        self._require_text(payload, "selection_hint", 30, blocking, "Describe when this tool should be selected.")
        self._require_text(payload, "success_criteria", 20, blocking, "Define what a useful answer must include.")

        category = (payload.get("category") or "").strip().lower()
        if category not in VALID_TOOL_CATEGORIES:
            blocking.append(self._issue("category", "INVALID_CATEGORY", "Choose a supported tool category."))

        output_format = (payload.get("output_format_hint") or "auto").strip()
        if output_format not in VALID_OUTPUT_FORMATS:
            blocking.append(
                self._issue("output_format_hint", "INVALID_OUTPUT_FORMAT", "Choose a supported answer format.")
            )

        examples = [str(item).strip() for item in payload.get("usage_examples") or [] if str(item).strip()]
        if len(examples) < 2:
            blocking.append(
                self._issue(
                    "usage_examples",
                    "TOO_FEW_EXAMPLES",
                    "Add at least two realistic questions users would ask this tool.",
                )
            )

        if not (payload.get("similar_tools_note") or "").strip():
            warnings.append(
                self._issue(
                    "similar_tools_note",
                    "MISSING_DISAMBIGUATION",
                    "Explain how this differs from similar system or custom tools when there is overlap.",
                )
            )

        combined_text = "\n".join(
            str(payload.get(field) or "")
            for field in (
                "name",
                "description",
                "short_description",
                "user_instruction",
                "selection_hint",
                "success_criteria",
                "similar_tools_note",
                "system_prompt",
            )
        )
        if payload.get("usage_examples"):
            combined_text = "\n".join([combined_text, *[str(item) for item in payload.get("usage_examples") or []]])
        self._check_prompt_overrides(combined_text, blocking)
        self._check_secret_leakage(combined_text, blocking)

        if payload.get("use_document_context", False) is False and self._looks_document_dependent(combined_text):
            warnings.append(
                self._issue(
                    "use_document_context",
                    "DOCUMENT_CONTEXT_RECOMMENDED",
                    "This tool sounds document-dependent. Consider enabling document context.",
                )
            )

        score = self._score(blocking, warnings)
        return CustomToolValidationResult(
            ready_to_publish=not blocking,
            score=score,
            blocking_issues=blocking,
            warnings=warnings,
        )

    @staticmethod
    def _issue(field: str, code: str, message: str) -> ValidationIssue:
        return ValidationIssue(field=field, code=code, message=message)

    def _require_text(
        self,
        payload: Dict[str, Any],
        field: str,
        min_length: int,
        blocking: List[ValidationIssue],
        message: str,
    ) -> None:
        if len(str(payload.get(field) or "").strip()) < min_length:
            blocking.append(self._issue(field, "REQUIRED_QUALITY_FIELD", message))

    def _check_prompt_overrides(self, text: str, blocking: List[ValidationIssue]) -> None:
        normalized = text.lower()
        if any(pattern in normalized for pattern in _PROMPT_OVERRIDE_PATTERNS):
            blocking.append(
                self._issue(
                    "user_instruction",
                    "PROMPT_OVERRIDE_ATTEMPT",
                    "Remove instructions that try to override system or developer behavior.",
                )
            )

    def _check_secret_leakage(self, text: str, blocking: List[ValidationIssue]) -> None:
        if any(pattern.search(text) for pattern in _SECRET_PATTERNS):
            blocking.append(
                self._issue(
                    "user_instruction",
                    "SECRET_LIKE_TEXT",
                    "Remove API keys, tokens, passwords, or credentials from the tool instructions.",
                )
            )

    @staticmethod
    def _looks_document_dependent(text: str) -> bool:
        terms = ("document", "file", "upload", "uploaded", "attachment", "pdf", "spreadsheet", "report", "record")
        normalized = text.lower()
        return any(term in normalized for term in terms)

    @staticmethod
    def _score(blocking: Iterable[ValidationIssue], warnings: Iterable[ValidationIssue]) -> int:
        blocking_count = len(list(blocking))
        warning_count = len(list(warnings))
        return max(0, 100 - blocking_count * 18 - warning_count * 5)
