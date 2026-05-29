"""Dispatch and process async Legal intelligence judge jobs.

The faithfulness judge is observe-only QA. It runs after a summary is already
completed, so judge latency or failure cannot block the lawyer from receiving a
brief. Jobs are deduplicated by summary and stale-checked before spending CE/LLM
tokens.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from services.verticals.legal.intelligence.judges import (
    build_faithfulness_judge_packet,
    create_or_reuse_judge_job,
)
from services.verticals.legal.intelligence.judges.worker import (
    merge_judge_metadata,
    run_faithfulness_judge_job,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract

logger = StructuredLogger.get_logger("business-service.legal.summary")


class LegalMatterAISummaryJudgeDispatchMixin(LegalMatterAISummaryHostContract):
    """Create, queue, and process observe-only judge jobs."""

    def _dispatch_async_faithfulness_judge(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        completed_summary: dict[str, Any],
        generation_mode: str,
        research_policy: str,
        summary_sections: dict[str, Any],
        brief_change_summary: dict[str, Any],
        matter_intelligence_packet: dict[str, Any],
        base_summary: dict[str, Any] | None,
        research_results: dict[str, Any],
        observation: dict[str, Any] | None,
    ) -> None:
        """Create and queue the async judge job when enabled."""

        if not bool(getattr(self.settings, "legal_intelligence_faithfulness_judge_enabled", True)):
            return
        if not bool(getattr(self.settings, "legal_intelligence_faithfulness_judge_async", True)):
            return
        judge_packet = build_faithfulness_judge_packet(
            summary_id=str(completed_summary.get("summary_id") or summary.get("summary_id") or ""),
            matter_id=str(matter.get("matter_id") or ""),
            generation_mode=generation_mode,
            research_policy=research_policy,
            summary_sections=summary_sections,
            brief_change_summary=brief_change_summary,
            matter_intelligence_packet=matter_intelligence_packet,
            previous_summary=base_summary,
            research_results=research_results,
            source_packet_hash=summary.get("summary_source_hash"),
        )
        job, created = create_or_reuse_judge_job(
            repository=self.legal_intelligence_judge_job_repository,
            business_id=business_id,
            matter_id=str(matter.get("matter_id") or ""),
            summary_id=str(completed_summary.get("summary_id") or summary.get("summary_id") or ""),
            observation_id=(observation or {}).get("observation_id"),
            generation_mode=generation_mode,
            research_policy=research_policy,
            source_packet_hash=summary.get("summary_source_hash"),
            judge_packet=judge_packet,
        )
        if not job or not created:
            return
        self._queue_legal_intelligence_judge_job(job)

    def process_legal_intelligence_judge_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process one queued observe-only judge job."""

        if not self.legal_intelligence_judge_job_repository:
            return None
        job_id = self._required_message_string(message, "job_id")
        job = self.legal_intelligence_judge_job_repository.find_by_id(job_id=job_id)
        if not job:
            return None
        if job.get("status") in {"completed", "failed", "skipped"}:
            return job
        started = self.legal_intelligence_judge_job_repository.mark_started(job_id=job_id) or job
        summary = self.matter_ai_summary_repository.find_by_id(
            business_id=started["business_id"],
            summary_id=started["summary_id"],
        )
        if not summary or summary.get("status") != "completed":
            return self.legal_intelligence_judge_job_repository.mark_skipped(
                job_id=job_id,
                skip_reason="summary_no_longer_completed",
            )
        latest = self.matter_ai_summary_repository.find_latest_completed(
            business_id=started["business_id"],
            matter_id=started["matter_id"],
        )
        if latest and latest.get("summary_id") != summary.get("summary_id"):
            return self.legal_intelligence_judge_job_repository.mark_skipped(
                job_id=job_id,
                skip_reason="superseded_by_newer_summary",
            )
        matter = self.repository.find_by_id(started["business_id"], started["matter_id"]) or {}
        try:
            judge_result = run_faithfulness_judge_job(
                context_engine_adapter=self.context_engine_adapter,
                settings=self.settings,
                business_id=started["business_id"],
                user_id=summary.get("generated_by") or "system:legal-matter-summary",
                matter_id=started["matter_id"],
                project_id=matter.get("linked_project_id"),
                run_id=f"{summary['summary_id']}:faithfulness-judge",
                judge_packet=started.get("judge_packet") or {},
                source_packet_hash=started.get("source_packet_hash"),
                ce_tier=self._ce_tier_for_plan("free"),
                token_budget=self.derive_token_budget("free", "matter_ai_summary"),
            )
            observation = None
            if self.legal_intelligence:
                observation = self.legal_intelligence.attach_judge_result_to_observation(
                    observation_id=started.get("observation_id"),
                    judge_result=judge_result,
                )
            existing_metadata = (summary.get("model_metadata") or {}).get("legal_intelligence") or {}
            self.matter_ai_summary_repository.patch_legal_intelligence_metadata(
                business_id=started["business_id"],
                summary_id=summary["summary_id"],
                legal_intelligence_metadata=merge_judge_metadata(
                    existing_metadata=existing_metadata,
                    judge_result=judge_result,
                    observation_id=(observation or {}).get("observation_id") or started.get("observation_id"),
                ),
            )
            return self.legal_intelligence_judge_job_repository.mark_completed(job_id=job_id)
        except Exception as exc:  # noqa: BLE001 - judge failures are QA workflow failures only.
            logger.warning(
                "Legal intelligence judge job failed",
                component="LegalMatterService",
                operation="process_legal_intelligence_judge_message",
                business_id=started.get("business_id"),
                matter_id=started.get("matter_id"),
                summary_id=started.get("summary_id"),
                job_id=job_id,
                error_type=exc.__class__.__name__,
            )
            return self.legal_intelligence_judge_job_repository.mark_failed(
                job_id=job_id,
                failure_reason=str(exc),
            )
