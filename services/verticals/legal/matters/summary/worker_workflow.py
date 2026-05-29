"""Worker-side processing for Legal matter AI summaries.

This file owns the asynchronous execution path. It validates the worker message,
reloads the current matter and source snapshot, rejects stale source hashes,
calls CE through the injected adapter, and persists a terminal summary state.
"""

from __future__ import annotations

from typing import Any

from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.matters.summary.constants import MATTER_AI_SUMMARY_ACTION
from services.verticals.legal.matters.summary.enrichment.current_status import (
    LegalMatterCurrentStatusProjector,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.policies.matter_summary_temporal_truth import apply_matter_summary_temporal_guard


class LegalMatterAISummaryWorkerWorkflowMixin(LegalMatterAISummaryHostContract):
    """Process queued matter-summary messages and persist terminal status.

    The worker is intentionally defensive: queue messages carry IDs, not trusted
    business content. The current matter and court source snapshot are reloaded from
    repositories before CE is called.
    """

    def process_matter_ai_summary_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process one worker message created by request-side orchestration.

        Returns the existing completed row for idempotent replays. Otherwise it
        verifies the source snapshot still matches the persisted source hash
        before doing expensive CE work.
        """

        if message.get("action") != MATTER_AI_SUMMARY_ACTION:
            raise ValueError("Unsupported Legal matter AI summary worker action")
        business_id = self._required_message_string(message, "business_id")
        matter_id = self._required_message_string(message, "matter_id")
        summary_id = self._required_message_string(message, "summary_id")
        summary = self._matter_ai_summary_record(
            business_id=business_id,
            summary_id=summary_id,
        )
        if not summary:
            raise ValueError("Legal matter AI summary record was not found")
        if summary.get("status") == "completed":
            return summary

        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal matter not found",
            )
        snapshot_id = str(summary.get("source_snapshot_id") or message.get("source_snapshot_id") or "").strip()
        snapshot = self.snapshot_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        if not snapshot:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal import source snapshot not found",
            )
        normalized_payload = self._normalized_payload_from_snapshot(snapshot)
        source_hash = self.matter_ai_summary_repository.summary_source_hash_for_payload(normalized_payload)
        if source_hash != summary.get("summary_source_hash"):
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal import source snapshot changed before summary generation",
                warnings=[
                    {
                        "code": "LEGAL_MATTER_SUMMARY_SOURCE_CHANGED",
                        "message": (
                            "The normalized court snapshot changed. Import confirm should request a new summary."
                        ),
                    }
                ],
            )
        return self._generate_matter_ai_summary(
            business_id=business_id,
            matter=matter,
            summary=summary,
            normalized_payload=normalized_payload,
        )

    def _generate_matter_ai_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Generate and persist one summary from a verified source payload.

        CE failures and invalid CE schemas become failed summary rows rather than
        exceptions escaping the worker. That gives the product a visible terminal
        state and keeps queue retries from repeating unrecoverable schema errors.
        """
        if not self.context_engine_adapter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Context Engine adapter is not configured",
            )
        self.matter_ai_summary_repository.mark_started(
            business_id=business_id,
            summary_id=summary["summary_id"],
        )
        run_id = self._request_id(business_id, operation="matter-summary")
        workflow = "court_refresh" if summary.get("generation_mode") == "court_refresh" else "initial"
        matter_brief = self._build_matter_ai_summary_brief(
            matter=matter,
            normalized_payload=normalized_payload,
        )
        classification = self._classify_legal_summary_source(
            matter=matter,
            normalized_payload=normalized_payload,
            matter_brief=matter_brief,
        )
        payload = self._matter_ai_summary_ce_payload(
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=run_id,
            matter_brief=matter_brief,
        )
        schema_attempts: list[dict[str, Any]] = []
        try:
            parsed = self._extract_initial_summary_with_schema_retries(
                payload=payload,
                run_id=run_id,
                schema_attempts=schema_attempts,
            )
            parsed["summary_sections"], temporal_warnings = apply_matter_summary_temporal_guard(
                summary_sections=parsed["summary_sections"],
                matter_facts=matter,
            )
            if temporal_warnings:
                parsed["warnings"] = [*parsed["warnings"], *temporal_warnings]
            projected_status = LegalMatterCurrentStatusProjector().project_from_normalized_snapshot(
                matter=matter,
                normalized_payload=normalized_payload,
            )
            if projected_status:
                parsed["summary_sections"]["current_status"] = projected_status["value"]
            validation_result = self._validate_legal_summary_specificity(
                business_id=business_id,
                matter_id=matter["matter_id"],
                summary_id=summary["summary_id"],
                workflow=workflow,
                classification=classification,
                summary_sections=parsed["summary_sections"],
                research_results=parsed["research_results"],
            )
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
            )
        except ValueError as exc:
            model_metadata: dict[str, Any] = {"raw_response_status": "invalid_schema"}
            if schema_attempts:
                model_metadata["schema_attempts"] = schema_attempts
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
                model_metadata=model_metadata,
            )

        if validation_result.action == "reject":
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason="Legal intelligence specificity validation failed",
                warnings=validation_result.warnings,
                model_metadata={
                    **parsed["model_metadata"],
                    "ce_request_id": run_id,
                    "summary_source_hash": summary.get("summary_source_hash"),
                    "legal_intelligence": self._legal_intelligence_metadata(
                        classification=classification,
                        validation_result=validation_result,
                    ),
                },
            )

        completed = self.matter_ai_summary_repository.mark_completed(
            business_id=business_id,
            summary_id=summary["summary_id"],
            summary_sections=parsed["summary_sections"],
            research_results=parsed["research_results"],
            warnings=[*parsed["warnings"], *validation_result.warnings],
            model_metadata={
                **parsed["model_metadata"],
                "ce_request_id": run_id,
                "summary_source_hash": summary.get("summary_source_hash"),
                "legal_intelligence": self._legal_intelligence_metadata(
                    classification=classification,
                    validation_result=validation_result,
                ),
            },
            source_manifest=summary.get("source_manifest") or {},
        )
        if completed and summary.get("generation_mode") == "court_refresh":
            self.repository.mark_summary_enriched(business_id, matter["matter_id"], pending_count=0)
        return completed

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

    def _matter_ai_summary_record(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        """Read a summary row through the configured repository boundary."""
        if not self.matter_ai_summary_repository:
            return None
        return self.matter_ai_summary_repository.find_by_id(
            business_id=business_id,
            summary_id=summary_id,
        )

    def _required_message_string(self, message: dict[str, Any], key: str) -> str:
        """Fail fast when a worker message lacks a required routing field."""
        value = str(message.get(key) or "").strip()
        if not value:
            raise ValueError(f"Legal matter AI summary worker message missing {key}")
        return value

    def _legal_intelligence_classification_from_brief(self, matter_brief: dict[str, Any]):
        payload = (
            ((matter_brief.get("provider_evidence") or {}).get("legal_intelligence"))
            if isinstance(matter_brief, dict)
            else None
        )
        if not payload:
            return None
        from models.verticals.legal import LegalCourtPayloadClassification

        return LegalCourtPayloadClassification.model_validate(payload)

    def _classify_legal_summary_source(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
        matter_brief: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if legal_intelligence:
            classification = legal_intelligence.classify_court_payload(
                matter=matter,
                normalized_payload=normalized_payload,
            )
            if classification:
                return classification
        return self._legal_intelligence_classification_from_brief(matter_brief)

    def _validate_legal_summary_specificity(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_id: str,
        workflow: str,
        classification,
        summary_sections: dict[str, Any],
        research_results: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            from models.verticals.legal import LegalSpecificityValidationResult

            return LegalSpecificityValidationResult(mode="observe", valid=True, action="pass")
        result = legal_intelligence.validate_summary_sections(
            summary_sections=summary_sections,
            classification=classification,
            research_results=research_results,
            workflow=workflow,
        )
        legal_intelligence.record_observation(
            business_id=business_id,
            matter_id=matter_id,
            workflow=workflow,
            summary_id=summary_id,
            classification=classification,
            validation_result=result,
        )
        return result

    def _legal_intelligence_metadata(self, *, classification, validation_result) -> dict[str, Any]:
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            return {"enabled": False}
        return legal_intelligence.compact_metadata(
            classification=classification,
            validation_result=validation_result,
        )
