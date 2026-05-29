"""Read-repair helpers for stuck Legal matter intelligence runs.

These methods are intentionally outside `request_workflow.py` because they are
operational hygiene, not request intent. Status reads and refresh requests call
them before deciding what the lawyer can do next.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from shared_layer.logging import StructuredLogger

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract

logger = StructuredLogger.get_logger("business-service")


class LegalMatterAISummaryRunRepairMixin(LegalMatterAISummaryHostContract):
    """Fail worker runs that started but outlived the CE timeout window."""

    def _fail_timed_out_started_matter_ai_summary_runs(self, *, business_id: str, matter_id: str) -> int:
        if not self.matter_ai_summary_repository:
            return 0
        timeout_seconds = self._matter_ai_summary_started_run_timeout_seconds()
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=timeout_seconds)
        failure_reason = (
            "Matter intelligence refresh did not finish inside the worker timeout window. "
            "Retry after confirming Context Engine is running."
        )
        failer = getattr(self.matter_ai_summary_repository, "fail_started_pending_older_than", None)
        if not callable(failer):
            return 0
        failed_count = failer(
            business_id=business_id,
            matter_id=matter_id,
            cutoff=cutoff,
            failure_reason=failure_reason,
        )
        if failed_count:
            logger.warning(
                "Failed timed-out Legal matter AI summary run",
                component="LegalMatterService",
                operation="fail_timed_out_started_matter_ai_summary_runs",
                business_id=business_id,
                matter_id=matter_id,
                failed_count=failed_count,
                timeout_seconds=timeout_seconds,
            )
        return int(failed_count or 0)

    def _matter_ai_summary_started_run_timeout_seconds(self) -> int:
        configured = int(getattr(self.settings, "matter_ai_summary_ce_timeout_seconds", 120) or 120)
        return max(120, configured + 60)
