"""Bounded schema recovery ladder for Legal intelligence brief generation.

The ladder is fixed on purpose: one normal call, one full retry, then one
repair-only call when the malformed output already contains useful matter
content. More retries would hide prompt/tool-schema problems and make the
product unpredictable. Recovery is a reliability bridge, not a replacement for
fixing repeated MCP prompt failures.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.matters.summary.schema_recovery.ce_request import build_schema_repair_payload
from services.verticals.legal.matters.summary.schema_recovery.ce_response import parse_schema_repair_response
from services.verticals.legal.matters.summary.schema_recovery.deterministic import (
    deterministic_repair_payload,
    diagnostic_has_repairable_content,
)
from services.verticals.legal.matters.summary.schema_recovery.diagnostics import (
    LegalMatterSummaryRecoveryError,
    LegalMatterSummarySchemaDiagnostic,
    diagnostic_from_exception,
)

CE_REQUEST_ID_MAX_LENGTH = 100


class LegalMatterAISummarySchemaRecoveryMixin(LegalMatterAISummaryHostContract):
    """Call CE and recover malformed but useful Legal summary envelopes."""

    def _extract_matter_ai_summary_with_recovery(
        self,
        *,
        payload: dict[str, Any],
        run_id: str,
        business_id: str,
        matter_id: str,
        user_id: str,
        generation_mode: str,
    ) -> dict[str, Any]:
        """Run bounded summary generation and schema recovery attempts."""

        full_retry_attempts = max(
            0,
            min(1, int(getattr(self.settings, "matter_ai_summary_ce_schema_retry_attempts", 1) or 0)),
        )
        attempts: list[dict[str, Any]] = []
        last_diagnostic: LegalMatterSummarySchemaDiagnostic | None = None

        for attempt_index in range(full_retry_attempts + 1):
            request_id = self._bounded_ce_request_id(
                run_id if attempt_index == 0 else f"{run_id}:schema-retry-{attempt_index}"
            )
            attempt_payload = {**payload, "request_id": request_id}
            ce_response = self.context_engine_adapter.extract_structured(attempt_payload, request_id=request_id)
            try:
                parsed = self._matter_ai_summary_from_ce_response(ce_response)
            except ValueError as exc:
                diagnostic = diagnostic_from_exception(exc, ce_response)
                attempt_metadata = diagnostic.metadata(attempt=attempt_index + 1)
                attempt_metadata["request_id"] = request_id
                attempts.append(attempt_metadata)
                last_diagnostic = diagnostic
                if attempt_index < full_retry_attempts and self._is_summary_schema_retryable(diagnostic):
                    continue
                break
            parsed.setdefault("model_metadata", {})["ce_request_id"] = request_id
            self._stamp_schema_recovery_metadata(
                parsed,
                status="not_needed",
                attempts=attempts,
                full_generation_attempts=attempt_index + 1,
                repair_attempts=0,
            )
            return parsed

        if last_diagnostic is None:
            raise LegalMatterSummaryRecoveryError(
                "CE response did not include matter_ai_summary",
                model_metadata=self._schema_recovery_failure_metadata(
                    attempts=attempts,
                    full_generation_attempts=full_retry_attempts + 1,
                    repair_attempts=0,
                    repair_method=None,
                ),
            )

        deterministic_payload = deterministic_repair_payload(last_diagnostic)
        if deterministic_payload:
            parsed = self._matter_ai_summary_from_ce_response(
                {
                    "structured_data": deterministic_payload,
                    "model_name": last_diagnostic.model_name,
                    "tools_used": last_diagnostic.tools_used,
                }
            )
            parsed.setdefault("model_metadata", {})["ce_request_id"] = attempts[-1].get("request_id")
            self._stamp_schema_recovery_metadata(
                parsed,
                status="deterministic_recovered",
                attempts=attempts,
                full_generation_attempts=full_retry_attempts + 1,
                repair_attempts=0,
                repair_method="deterministic_wrap",
            )
            self._append_schema_recovered_warning(parsed)
            return parsed

        repair_attempts = 0
        if self._schema_repair_enabled() and diagnostic_has_repairable_content(last_diagnostic):
            repair_attempts = 1
            repair_run_id = self._bounded_ce_request_id(f"{run_id}:schema-repair-1")
            repair_payload = build_schema_repair_payload(
                business_id=business_id,
                user_id=user_id,
                matter_id=matter_id,
                run_id=repair_run_id,
                generation_mode=generation_mode,
                diagnostic=last_diagnostic,
                tier=self._ce_tier_for_plan(PlanCode.FREE),
                token_budget=self.derive_token_budget(PlanCode.FREE, "matter_ai_summary"),
                timeout_seconds=self.settings.matter_ai_summary_ce_timeout_seconds,
            )
            try:
                repair_response = self.context_engine_adapter.extract_structured(
                    repair_payload,
                    request_id=repair_run_id,
                )
            except (
                ContextEngineTimeoutError,
                ContextEngineUnavailableError,
                ContextEngineAdapterError,
            ) as exc:
                raise LegalMatterSummaryRecoveryError(
                    str(exc),
                    model_metadata=self._schema_recovery_failure_metadata(
                        attempts=attempts,
                        full_generation_attempts=full_retry_attempts + 1,
                        repair_attempts=1,
                        repair_method="llm_schema_repair",
                    ),
                ) from exc
            repaired_payload = parse_schema_repair_response(repair_response)
            if repaired_payload:
                repaired_response = {
                    "structured_data": repaired_payload,
                    "model_name": repair_response.get("model_name") or last_diagnostic.model_name,
                    "token_usage": repair_response.get("token_usage"),
                    "tools_used": repair_response.get("tools_used"),
                }
                try:
                    parsed = self._matter_ai_summary_from_ce_response(repaired_response)
                except ValueError as exc:
                    repair_diagnostic = diagnostic_from_exception(exc, repaired_response)
                    raise LegalMatterSummaryRecoveryError(
                        str(exc),
                        model_metadata=self._schema_recovery_failure_metadata(
                            attempts=[
                                *attempts,
                                repair_diagnostic.metadata(attempt=full_retry_attempts + 2),
                            ],
                            full_generation_attempts=full_retry_attempts + 1,
                            repair_attempts=1,
                            repair_method="llm_schema_repair",
                        ),
                    ) from exc
                parsed.setdefault("model_metadata", {})["ce_request_id"] = repair_run_id
                self._stamp_schema_recovery_metadata(
                    parsed,
                    status="llm_recovered",
                    attempts=attempts,
                    full_generation_attempts=full_retry_attempts + 1,
                    repair_attempts=1,
                    repair_method="llm_schema_repair",
                )
                self._append_schema_recovered_warning(parsed)
                return parsed

        raise LegalMatterSummaryRecoveryError(
            last_diagnostic.error_message,
            model_metadata=self._schema_recovery_failure_metadata(
                attempts=attempts,
                full_generation_attempts=full_retry_attempts + 1,
                repair_attempts=repair_attempts,
                repair_method="llm_schema_repair" if repair_attempts else None,
            ),
        )

    @staticmethod
    def _bounded_ce_request_id(value: str) -> str:
        """Return a CE-safe request id while preserving traceability.

        CE rejects request_id values above 100 characters. Legal summary run ids
        intentionally include operation, business id, and a UUID, so child retry
        ids must be compacted before crossing the CE boundary.
        """

        request_id = str(value or "legal-summary")
        if len(request_id) <= CE_REQUEST_ID_MAX_LENGTH:
            return request_id
        digest = hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:16]
        suffix = ""
        if ":" in request_id:
            candidate_suffix = request_id.rsplit(":", 1)[-1]
            if 0 < len(candidate_suffix) <= 32:
                suffix = f":{candidate_suffix}"
        head_length = CE_REQUEST_ID_MAX_LENGTH - len(digest) - 1 - len(suffix)
        return f"{request_id[:head_length]}:{digest}{suffix}"

    def _is_summary_schema_retryable(self, diagnostic: LegalMatterSummarySchemaDiagnostic) -> bool:
        return diagnostic.schema_error_code in {
            "invalid_json",
            "empty_response",
            "missing_matter_ai_summary",
            "missing_summary_sections",
            "empty_summary_sections",
            "wrong_summary_sections_type",
            "tool_status_failed",
            "unsupported_envelope",
            "unrelated_or_unusable_content",
        }

    def _schema_repair_enabled(self) -> bool:
        return bool(getattr(self.settings, "matter_ai_summary_schema_repair_enabled", True)) and (
            int(getattr(self.settings, "matter_ai_summary_schema_repair_max_attempts", 1) or 0) > 0
        )

    def _stamp_schema_recovery_metadata(
        self,
        parsed: dict[str, Any],
        *,
        status: str,
        attempts: list[dict[str, Any]],
        full_generation_attempts: int,
        repair_attempts: int,
        repair_method: str | None = None,
    ) -> None:
        metadata = parsed.setdefault("model_metadata", {})
        if attempts:
            metadata["schema_attempts"] = attempts
            metadata["schema_retry_count"] = len(attempts)
        metadata["schema_recovery"] = {
            "status": status,
            "attempt_count": full_generation_attempts + repair_attempts,
            "full_generation_attempts": full_generation_attempts,
            "repair_attempts": repair_attempts,
            "error_codes": [
                attempt.get("schema_error_code") for attempt in attempts if attempt.get("schema_error_code")
            ],
            "repair_method": repair_method,
            "recovered_at": datetime.now(timezone.utc).isoformat() if status != "not_needed" else None,
        }

    def _schema_recovery_failure_metadata(
        self,
        *,
        attempts: list[dict[str, Any]],
        full_generation_attempts: int,
        repair_attempts: int,
        repair_method: str | None,
    ) -> dict[str, Any]:
        """Return compact metadata for terminal malformed-summary failures."""

        return {
            "raw_response_status": "invalid_schema",
            "schema_attempts": attempts,
            "schema_retry_count": len(attempts),
            "schema_recovery": {
                "status": "unrecoverable",
                "attempt_count": full_generation_attempts + repair_attempts,
                "full_generation_attempts": full_generation_attempts,
                "repair_attempts": repair_attempts,
                "error_codes": [
                    attempt.get("schema_error_code") for attempt in attempts if attempt.get("schema_error_code")
                ],
                "repair_method": repair_method,
                "recovered_at": None,
            },
        }

    @staticmethod
    def _append_schema_recovered_warning(parsed: dict[str, Any]) -> None:
        warnings = parsed.setdefault("warnings", [])
        warnings.append(
            {
                "code": "LEGAL_SUMMARY_SCHEMA_RECOVERED",
                "severity": "warning",
                "message": (
                    "Brief formatting was recovered from a malformed AI response. "
                    "Review source material before relying."
                ),
            }
        )
