"""Queue dispatch helpers for Legal matter AI summary jobs.

This file owns transport handoff from Business Service to the async worker. It
knows how to build the versioned message and how to send it through the injected
summary transport. It does not decide summary content and it does not touch CE.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from services.verticals.legal.matters.summary.constants import (
    LEGAL_INTELLIGENCE_JUDGE_ACTION,
    MATTER_AI_SUMMARY_ACTION,
    MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.matters.summary.worker.local_worker import start_local_summary_worker

logger = StructuredLogger.get_logger("business-service")


class LegalMatterAISummaryQueueDispatchMixin(LegalMatterAISummaryHostContract):
    """Build and send asynchronous matter-summary worker messages.

    Queue failure must not fail matter import confirmation. In strict
    environments missing queue/transport wiring is persisted as a failed summary
    row so operators see the problem instead of silently losing work.
    """

    def _queue_matter_ai_summary_generation(self, summary: dict[str, Any]) -> None:
        """Send one pending summary row to the worker queue.

        The repository row already exists before this method runs. That is the
        durability boundary: if dispatch succeeds, the row becomes queued; if
        dispatch cannot happen, the row records a safe failure reason.
        """
        if not self.settings.matter_ai_summary_queue_url:
            if self._local_summary_worker_enabled():
                message = self._matter_ai_summary_message(summary)
                self.matter_ai_summary_repository.mark_queued(
                    business_id=summary["business_id"],
                    summary_id=summary["summary_id"],
                )
                self._start_local_summary_worker(
                    message=message,
                    action="generate",
                    target=self.process_matter_ai_summary_message,
                )
                return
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
                failure_reason=f"Could not queue matter AI summary generation: {_safe_error_message(exc)}",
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
        """Build the worker payload from persisted summary state.

        Only identifiers and source hashes cross the queue. The worker reloads
        the matter and court source snapshot before calling CE, which prevents stale
        in-memory data from becoming the source of truth.
        """
        return {
            "schema_version": MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
            "action": MATTER_AI_SUMMARY_ACTION,
            "business_id": summary["business_id"],
            "matter_id": summary["matter_id"],
            "summary_id": summary["summary_id"],
            "source_snapshot_id": summary["source_snapshot_id"],
            "summary_source_hash": summary["summary_source_hash"],
            "summary_input_hash": summary.get("summary_input_hash"),
            "generation_mode": summary.get("generation_mode"),
            "research_policy": summary.get("research_policy"),
            "base_summary_id": summary.get("base_summary_id"),
            "user_id": summary.get("generated_by"),
            "idempotency_key": summary["idempotency_key"],
        }

    def _queue_legal_intelligence_judge_job(self, job: dict[str, Any]) -> None:
        """Send one observe-only judge job after summary completion.

        Judge queue failure marks only the judge job failed. The completed brief
        remains completed because the judge is internal QA, not product value
        required before a lawyer can use the brief.
        """

        message = self._legal_intelligence_judge_message(job)
        if not self.settings.matter_ai_summary_queue_url:
            if self._local_summary_worker_enabled():
                self._start_local_summary_worker(
                    message=message,
                    action="observe",
                    target=self.process_legal_intelligence_judge_message,
                )
                return
            self._mark_judge_job_failed(job, "Legal matter AI summary queue is not configured")
            return
        if not self.matter_ai_summary_transport:
            self._mark_judge_job_failed(job, "Legal matter AI summary transport is not configured")
            return
        try:
            self.matter_ai_summary_transport.send_summary_message(
                queue_url=self.settings.matter_ai_summary_queue_url,
                message=message,
                message_group_id=f"legal-intelligence-judge:{job['business_id']}:{job['matter_id']}",
                deduplication_id=message["idempotency_key"],
            )
        except Exception as exc:  # noqa: BLE001 - judge dispatch must not affect summary status.
            self._mark_judge_job_failed(
                job,
                f"Could not queue Legal intelligence judge job: {_safe_error_message(exc)}",
            )
            logger.warning(
                "Could not queue Legal intelligence judge job",
                component="LegalMatterService",
                operation="queue_legal_intelligence_judge_job",
                business_id=job.get("business_id"),
                matter_id=job.get("matter_id"),
                summary_id=job.get("summary_id"),
                job_id=job.get("job_id"),
                error_type=exc.__class__.__name__,
            )

    def _legal_intelligence_judge_message(self, job: dict[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION,
            "action": LEGAL_INTELLIGENCE_JUDGE_ACTION,
            "business_id": job["business_id"],
            "matter_id": job["matter_id"],
            "summary_id": job["summary_id"],
            "job_id": job["job_id"],
            "idempotency_key": f"legal-intelligence-judge:{job['summary_id']}",
        }

    def _mark_judge_job_failed(self, job: dict[str, Any], reason: str) -> None:
        if self.legal_intelligence_judge_job_repository:
            self.legal_intelligence_judge_job_repository.mark_failed(
                job_id=job["job_id"],
                failure_reason=reason,
            )

    def _log_fingerprint(self, value: Any) -> str:
        """Return a log-safe fingerprint without making logging a hard dependency."""
        try:
            from services.common.observability import log_fingerprint

            return log_fingerprint(value)
        except Exception:  # noqa: BLE001 - logging helper fallback only.
            return "<unavailable>"

    def _local_summary_worker_enabled(self) -> bool:
        """Whether local/dev may execute the real worker in-process.

        This is intentionally opt-in. Production-like environments must use SQS
        so import confirmation remains durable across process restarts.
        """

        return bool(
            getattr(self.settings, "matter_ai_summary_local_worker_enabled", False)
            and not self.settings.is_strict_environment
        )

    def _start_local_summary_worker(self, *, message: dict[str, Any], action: str, target) -> None:
        """Run the real summary worker off the request path for local QA/dev."""

        start_local_summary_worker(
            message=message,
            action=action,
            target=target,
            on_error=lambda exc: self._handle_local_summary_worker_error(
                message=message,
                action=action,
                exc=exc,
            ),
        )
        logger.info(
            "Started local Legal matter AI summary worker",
            component="LegalMatterService",
            operation="queue_matter_ai_summary_local_worker",
            business_id=message.get("business_id"),
            matter_id=message.get("matter_id"),
            summary_id=message.get("summary_id"),
            action=message.get("action"),
            idempotency_key_hash=self._log_fingerprint(message.get("idempotency_key")),
        )

    def _handle_local_summary_worker_error(self, *, message: dict[str, Any], action: str, exc: Exception) -> None:
        summary_id = message.get("summary_id")
        business_id = message.get("business_id")
        if message.get("action") == LEGAL_INTELLIGENCE_JUDGE_ACTION:
            job_id = message.get("job_id")
            if job_id and self.legal_intelligence_judge_job_repository:
                self.legal_intelligence_judge_job_repository.mark_failed(
                    job_id=job_id,
                    failure_reason=f"Local Legal intelligence judge worker failed: {_safe_error_message(exc)}",
                )
        elif business_id and summary_id and self.matter_ai_summary_repository:
            self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason=f"Local matter AI summary worker failed: {_safe_error_message(exc)}",
            )
        logger.warning(
            "Local Legal matter AI summary worker failed",
            component="LegalMatterService",
            operation="run_local_matter_ai_summary_worker",
            business_id=business_id,
            matter_id=message.get("matter_id"),
            summary_id=summary_id,
            action=action,
            error_type=exc.__class__.__name__,
        )


def _safe_error_message(exc: Exception) -> str:
    message = str(exc).strip()
    return (message or exc.__class__.__name__)[:300]
