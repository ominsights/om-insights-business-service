"""Typed diagnostics for malformed Legal intelligence brief responses.

Reason codes are product reliability data. Add a new code only after seeing a
real CE/MCP failure shape or a focused regression fixture. These diagnostics
help decide whether a response is repairable without hiding prompt/schema drift.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal

LegalMatterSummarySchemaErrorCode = Literal[
    "invalid_json",
    "empty_response",
    "missing_matter_ai_summary",
    "missing_summary_sections",
    "empty_summary_sections",
    "wrong_summary_sections_type",
    "tool_status_failed",
    "unsupported_envelope",
    "unrelated_or_unusable_content",
]


class LegalMatterSummarySchemaError(ValueError):
    """Parser error with enough context for bounded recovery policy."""

    def __init__(
        self,
        code: LegalMatterSummarySchemaErrorCode,
        message: str,
        *,
        ce_response: dict[str, Any] | None = None,
        raw_payload: Any | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.ce_response = ce_response or {}
        self.raw_payload = raw_payload


class LegalMatterSummaryRecoveryError(ValueError):
    """Terminal schema-recovery failure with repository-safe metadata.

    The worker catches this separately from plain parser failures so an
    unrecoverable brief keeps the full recovery trail. That trail is how
    production support distinguishes a prompt/schema drift issue from a generic
    CE transport failure.
    """

    def __init__(self, message: str, *, model_metadata: dict[str, Any]):
        super().__init__(message)
        self.model_metadata = model_metadata


@dataclass(frozen=True)
class LegalMatterSummarySchemaDiagnostic:
    """A safe, compact description of one malformed CE response."""

    schema_error_code: str
    error_message: str
    has_structured_data: bool
    structured_keys: list[str]
    has_response_text: bool
    response_prefix: str | None
    model_name: str | None
    tools_used: list[str]
    degradation_level: str | None
    degraded_reason: str | None
    raw_structured_data: Any | None
    raw_response_text: str | None

    def metadata(self, *, attempt: int) -> dict[str, Any]:
        """Return log/repository-safe attempt metadata."""

        return {
            "attempt": attempt,
            "schema_error_code": self.schema_error_code,
            "error": self.error_message[:600],
            "model_name": self.model_name,
            "has_structured_data": self.has_structured_data,
            "structured_keys": self.structured_keys[:20],
            "has_response_text": self.has_response_text,
            "response_prefix": self.response_prefix,
            "tools_used": self.tools_used[:10],
            "degradation_level": self.degradation_level,
            "degraded_reason": (self.degraded_reason or "")[:600] or None,
        }


def diagnostic_from_exception(
    exc: Exception,
    ce_response: dict[str, Any] | None,
) -> LegalMatterSummarySchemaDiagnostic:
    """Build a diagnostic from a parser exception and original CE envelope."""

    response = ce_response or {}
    structured = response.get("structured_data")
    response_text = str(response.get("response") or "").strip()
    code = getattr(exc, "code", None) or _infer_error_code(str(exc), structured, response_text)
    raw_payload = getattr(exc, "raw_payload", None)
    raw_failed_response = _extract_raw_failed_response(raw_payload, structured, response)
    raw_structured_data = raw_payload if raw_payload is not None else structured
    if raw_failed_response is not None:
        raw_structured_data = {
            "status": "failed",
            "raw_failed_response": raw_failed_response,
        }
    return LegalMatterSummarySchemaDiagnostic(
        schema_error_code=str(code),
        error_message=str(exc),
        has_structured_data=isinstance(structured, dict),
        structured_keys=sorted(str(key) for key in structured.keys()) if isinstance(structured, dict) else [],
        has_response_text=bool(response_text),
        response_prefix=response_text[:160] or None,
        model_name=response.get("model_name"),
        tools_used=response.get("tools_used") if isinstance(response.get("tools_used"), list) else [],
        degradation_level=str(structured.get("degradation_level") or "") if isinstance(structured, dict) else None,
        degraded_reason=str(structured.get("degraded_reason") or "") if isinstance(structured, dict) else None,
        raw_structured_data=raw_structured_data,
        raw_response_text=response_text[:4000] or None,
    )


def payload_from_diagnostic(diagnostic: LegalMatterSummarySchemaDiagnostic) -> Any | None:
    """Return the malformed structured object, parsing text only when possible."""

    if diagnostic.raw_structured_data is not None:
        raw = diagnostic.raw_structured_data
        if isinstance(raw, dict) and raw.get("raw_failed_response") is not None:
            failed_response = raw.get("raw_failed_response")
            if isinstance(failed_response, str):
                try:
                    return json.loads(failed_response)
                except (TypeError, json.JSONDecodeError):
                    return failed_response
            return failed_response
        return raw
    if not diagnostic.raw_response_text:
        return None
    try:
        return json.loads(diagnostic.raw_response_text)
    except (TypeError, json.JSONDecodeError):
        return diagnostic.raw_response_text


def _infer_error_code(error_message: str, structured: Any, response_text: str) -> str:
    reason = error_message.lower()
    status = str((structured or {}).get("status") if isinstance(structured, dict) else "").strip().lower()
    if status == "failed":
        return "tool_status_failed"
    if not response_text and not isinstance(structured, dict):
        return "empty_response"
    if "invalid json" in reason:
        return "invalid_json"
    if "matter_ai_summary" in reason:
        return "missing_matter_ai_summary"
    if "summary_sections" in reason and "type" in reason:
        return "wrong_summary_sections_type"
    if "summary_sections" in reason:
        return "missing_summary_sections"
    return "unsupported_envelope"


def _extract_raw_failed_response(*values: Any) -> str | None:
    """Find malformed tool JSON preserved inside CE/MCP failure wrappers."""

    for value in values:
        result = _raw_failed_response_from_value(value)
        if result:
            return result[:4000]
    return None


def _raw_failed_response_from_value(value: Any, *, depth: int = 0) -> str | None:
    if depth > 6:
        return None
    if isinstance(value, dict):
        for key in ("raw_failed_response", "raw_output", "model_output", "failed_response"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        for key in ("details", "error", "tool_error", "cause", "metadata", "structured_data"):
            nested = _raw_failed_response_from_value(value.get(key), depth=depth + 1)
            if nested:
                return nested
        for key in ("tool_errors", "execution_records", "errors"):
            nested = _raw_failed_response_from_value(value.get(key), depth=depth + 1)
            if nested:
                return nested
    if isinstance(value, list):
        for item in value:
            nested = _raw_failed_response_from_value(item, depth=depth + 1)
            if nested:
                return nested
    return None
