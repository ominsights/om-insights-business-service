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
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryWorkerWorkflowMixin(LegalMatterAISummaryHostContract):
    """Process queued matter-summary messages and persist terminal status.

    The worker is intentionally defensive: queue messages carry IDs, not trusted
    business content. The current matter and import snapshot are reloaded from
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
        snapshot = self.import_repository.find_by_id(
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
        source_hash = self.matter_ai_summary_repository.normalized_hash(normalized_payload)
        if source_hash != summary.get("source_normalized_hash"):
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
        matter_brief = self._build_matter_ai_summary_brief(
            matter=matter,
            normalized_payload=normalized_payload,
        )
        payload = self._matter_ai_summary_ce_payload(
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=run_id,
            matter_brief=matter_brief,
        )
        try:
            ce_response = self.context_engine_adapter.extract_structured(payload, request_id=run_id)
            parsed = self._matter_ai_summary_from_ce_response(ce_response)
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
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
                model_metadata={"raw_response_status": "invalid_schema"},
            )

        return self.matter_ai_summary_repository.mark_completed(
            business_id=business_id,
            summary_id=summary["summary_id"],
            summary_sections=parsed["summary_sections"],
            research_results=parsed["research_results"],
            warnings=parsed["warnings"],
            model_metadata={
                **parsed["model_metadata"],
                "ce_request_id": run_id,
                "source_normalized_hash": summary.get("source_normalized_hash"),
            },
            source_manifest=summary.get("source_manifest") or {},
        )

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
