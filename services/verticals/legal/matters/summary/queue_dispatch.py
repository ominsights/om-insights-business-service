"""Queue dispatch helpers for Legal matter AI summary jobs."""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from services.verticals.legal.matters.summary.constants import (
    MATTER_AI_SUMMARY_ACTION,
    MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract

logger = StructuredLogger.get_logger("business-service")


class LegalMatterAISummaryQueueDispatchMixin(LegalMatterAISummaryHostContract):
    """Build and send asynchronous matter-summary worker messages."""

    def _queue_matter_ai_summary_generation(self, summary: dict[str, Any]) -> None:
        if not self.settings.matter_ai_summary_queue_url:
            if self.settings.is_strict_environment:
                self.matter_ai_summary_repository.mark_failed(
                    business_id=summary["business_id"],
                    summary_id=summary["summary_id"],
                    failure_reason="Legal matter AI summary queue is not configured",
                )
            logger.warning(
                "Production legal matter AI summary worker is not wired yet",
                component="LegalMatterService",
                operation="queue_matter_ai_summary_generation",
                business_id=summary.get("business_id"),
                matter_id=summary.get("matter_id"),
                summary_id=summary.get("summary_id"),
                idempotency_key_hash=self._log_fingerprint(summary.get("idempotency_key")),
            )
            return
        if not self.matter_ai_summary_transport:
            self.matter_ai_summary_repository.mark_failed(
                business_id=summary["business_id"],
                summary_id=summary["summary_id"],
                failure_reason="Legal matter AI summary transport is not configured",
            )
            logger.warning(
                "Legal matter AI summary transport is not configured",
                component="LegalMatterService",
                operation="queue_matter_ai_summary_generation",
                business_id=summary.get("business_id"),
                matter_id=summary.get("matter_id"),
                summary_id=summary.get("summary_id"),
            )
            return
        message = self._matter_ai_summary_message(summary)
        try:
            self.matter_ai_summary_transport.send_summary_message(
                queue_url=self.settings.matter_ai_summary_queue_url,
                message=message,
                message_group_id=f"legal-matter-summary:{summary['business_id']}:{summary['matter_id']}",
                deduplication_id=message["idempotency_key"],
            )
            self.matter_ai_summary_repository.mark_queued(
                business_id=summary["business_id"],
                summary_id=summary["summary_id"],
            )
        except Exception as exc:  # noqa: BLE001 - queue send failure must not fail matter import.
            self.matter_ai_summary_repository.mark_failed(
                business_id=summary["business_id"],
                summary_id=summary["summary_id"],
                failure_reason=f"Could not queue matter AI summary generation: {self._error_message(exc)}",
            )
            logger.warning(
                "Could not queue legal matter AI summary generation",
                component="LegalMatterService",
                operation="queue_matter_ai_summary_generation",
                business_id=summary.get("business_id"),
                matter_id=summary.get("matter_id"),
                summary_id=summary.get("summary_id"),
                error_type=exc.__class__.__name__,
            )

    def _matter_ai_summary_message(self, summary: dict[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
            "action": MATTER_AI_SUMMARY_ACTION,
            "business_id": summary["business_id"],
            "matter_id": summary["matter_id"],
            "summary_id": summary["summary_id"],
            "source_snapshot_id": summary["source_snapshot_id"],
            "source_normalized_hash": summary["source_normalized_hash"],
            "user_id": summary.get("generated_by"),
            "idempotency_key": summary["idempotency_key"],
        }

    def _log_fingerprint(self, value: Any) -> str:
        try:
            from services.common.observability import log_fingerprint

            return log_fingerprint(value)
        except Exception:  # noqa: BLE001 - logging helper fallback only.
            return "<unavailable>"
