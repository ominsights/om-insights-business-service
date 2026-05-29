"""Schema retry helpers for Legal intelligence worker CE responses.

The worker retries only malformed CE summary envelopes. It does not retry
provider research failures or source-state mismatches because those need a fresh
source/status decision.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryWorkerSchemaRetryMixin(LegalMatterAISummaryHostContract):
    """Retry and record malformed CE summary response attempts."""

    def _extract_initial_summary_with_schema_retries(
        self,
        *,
        payload: dict[str, Any],
        run_id: str,
        schema_attempts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        retry_attempts = max(
            0,
            min(2, int(getattr(self.settings, "matter_ai_summary_ce_schema_retry_attempts", 1) or 0)),
        )
        last_error: ValueError | None = None
        for attempt in range(retry_attempts + 1):
            request_id = run_id if attempt == 0 else f"{run_id}:schema-retry-{attempt}"
            ce_response = self.context_engine_adapter.extract_structured(payload, request_id=request_id)
            try:
                parsed = self._matter_ai_summary_from_ce_response(ce_response)
            except ValueError as exc:
                last_error = exc
                schema_attempts.append(self._summary_schema_attempt_metadata(ce_response, attempt=attempt, error=exc))
                if attempt < retry_attempts and self._is_retryable_initial_summary_schema_error(exc, ce_response):
                    continue
                raise
            if schema_attempts:
                metadata = parsed.setdefault("model_metadata", {})
                metadata["schema_retry_count"] = len(schema_attempts)
                metadata["schema_attempts"] = schema_attempts
            return parsed
        raise last_error or ValueError("CE response did not include matter_ai_summary")

    def _is_retryable_initial_summary_schema_error(self, exc: ValueError, ce_response: dict[str, Any]) -> bool:
        reason = str(exc).lower()
        structured = ce_response.get("structured_data")
        status = str((structured or {}).get("status") if isinstance(structured, dict) else "").strip().lower()
        return (
            "matter_ai_summary" in reason
            or "summary_sections" in reason
            or "invalid json" in reason
            or "empty ce matter summary response" in reason
            or "non-object json" in reason
            or status == "failed"
        )

    def _summary_schema_attempt_metadata(
        self,
        ce_response: dict[str, Any],
        *,
        attempt: int,
        error: ValueError,
    ) -> dict[str, Any]:
        structured = ce_response.get("structured_data")
        response_text = str(ce_response.get("response") or "").strip()
        metadata: dict[str, Any] = {
            "attempt": attempt + 1,
            "error": str(error)[:600],
            "model_name": ce_response.get("model_name"),
            "has_structured_data": isinstance(structured, dict),
            "tools_used": ce_response.get("tools_used") if isinstance(ce_response.get("tools_used"), list) else [],
        }
        if isinstance(structured, dict):
            metadata["structured_status"] = structured.get("status")
            metadata["degradation_level"] = structured.get("degradation_level")
            metadata["degraded_reason"] = str(structured.get("degraded_reason") or "")[:600] or None
            metadata["structured_keys"] = sorted(str(key) for key in structured.keys())[:20]
        else:
            metadata["response_prefix"] = response_text[:160]
        return metadata
