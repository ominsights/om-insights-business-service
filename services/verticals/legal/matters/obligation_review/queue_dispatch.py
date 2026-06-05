"""Queue dispatch helpers for Legal obligation review runs."""

from __future__ import annotations

import hashlib
from typing import Any

from shared_layer.logging import StructuredLogger

from services.verticals.legal.matters.obligation_review.constants import (
    OBLIGATION_REVIEW_ACTION,
    OBLIGATION_REVIEW_MESSAGE_SCHEMA_VERSION,
)
from services.verticals.legal.matters.summary.worker.local_worker import start_local_summary_worker

logger = StructuredLogger.get_logger("business-service.legal.obligation-review")


class LegalMatterObligationReviewQueueMixin:
    """Send pending obligation review rows to the worker queue."""

    def _queue_obligation_review_run(self, run: dict[str, Any]) -> None:
        message = self._obligation_review_message(run)
        queue_url = getattr(self.settings, "obligation_review_queue_url", None)
        if not queue_url:
            if self._local_obligation_review_worker_enabled():
                self.extraction_run_repository.mark_queued(
                    business_id=run["business_id"],
                    run_id=run["run_id"],
                )
                start_local_summary_worker(
                    message=message,
                    action="obligation_review",
                    target=self.process_legal_obligation_review_message,
                    on_error=lambda exc: self.extraction_run_repository.mark_failed(
                        business_id=run["business_id"],
                        run_id=run["run_id"],
                        degraded_reason="Source review could not finish in local worker mode.",
                    ),
                )
                return
            self.extraction_run_repository.mark_failed(
                business_id=run["business_id"],
                run_id=run["run_id"],
                degraded_reason="Source review is not available right now.",
            )
            return
        if not getattr(self, "obligation_review_transport", None):
            self.extraction_run_repository.mark_failed(
                business_id=run["business_id"],
                run_id=run["run_id"],
                degraded_reason="Source review is not available right now.",
            )
            return
        try:
            self.obligation_review_transport.send_obligation_review_message(
                queue_url=queue_url,
                message=message,
                message_group_id=self._obligation_review_message_group_id(run),
                deduplication_id=self._obligation_review_deduplication_id(message["idempotency_key"]),
            )
        except Exception:  # noqa: BLE001 - transport boundary already logs detail.
            self.extraction_run_repository.mark_failed(
                business_id=run["business_id"],
                run_id=run["run_id"],
                degraded_reason="Source review could not be queued. Try again in a few minutes.",
            )
            return
        self.extraction_run_repository.mark_queued(
            business_id=run["business_id"],
            run_id=run["run_id"],
        )

    def _obligation_review_message(self, run: dict[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": OBLIGATION_REVIEW_MESSAGE_SCHEMA_VERSION,
            "action": OBLIGATION_REVIEW_ACTION,
            "business_id": run["business_id"],
            "matter_id": run["matter_id"],
            "run_id": run["run_id"],
            "source_packet_hash": run.get("source_packet_hash"),
            "idempotency_key": run["idempotency_key"],
        }

    def _obligation_review_deduplication_id(self, idempotency_key: str) -> str:
        digest = hashlib.sha256(str(idempotency_key).encode("utf-8")).hexdigest()
        return f"legal-obligation-review:{digest}"

    def _obligation_review_message_group_id(self, run: dict[str, Any]) -> str:
        matter_scope = f"{run.get('business_id')}:{run.get('matter_id')}"
        digest = hashlib.sha256(matter_scope.encode("utf-8")).hexdigest()
        return f"legal-obligation-review:{digest}"

    def _local_obligation_review_worker_enabled(self) -> bool:
        return bool(
            getattr(self.settings, "obligation_review_local_worker_enabled", False)
            and not self.settings.is_strict_environment
        )
