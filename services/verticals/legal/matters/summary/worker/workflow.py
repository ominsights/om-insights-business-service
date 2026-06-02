"""Worker-side processing for Legal matter intelligence briefs.

The worker has one CE summary path. It can generate an initial brief or a
delta-aware complete refresh, but both use the same tool and response parser.
Research, schema recovery, source-state checks, deterministic Legal QA, and
async judge dispatch live in sibling modules so this file stays focused on
orchestration.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.matters.summary.constants import MATTER_AI_SUMMARY_ACTION
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.matters.summary.schema_recovery import LegalMatterAISummarySchemaRecoveryMixin
from services.verticals.legal.matters.summary.schema_recovery.diagnostics import (
    LegalMatterSummaryRecoveryError,
)
from services.verticals.legal.matters.summary.worker.current_status import LegalMatterCurrentStatusProjector
from services.verticals.legal.matters.summary.worker.judge_dispatch import LegalMatterAISummaryJudgeDispatchMixin
from services.verticals.legal.matters.summary.worker.legal_intelligence_observer import (
    LegalMatterAISummaryLegalIntelligenceObserverMixin,
)
from services.verticals.legal.matters.summary.worker.research import LegalMatterAISummaryWorkerResearchMixin
from services.verticals.legal.matters.summary.worker.support import LegalMatterAISummaryWorkerSupportMixin
from services.verticals.legal.policies.matter_summary_temporal_truth import apply_matter_summary_temporal_guard

logger = StructuredLogger.get_logger("business-service.legal.summary")


class LegalMatterAISummaryWorkerWorkflowMixin(
    LegalMatterAISummaryWorkerResearchMixin,
    LegalMatterAISummarySchemaRecoveryMixin,
    LegalMatterAISummaryWorkerSupportMixin,
    LegalMatterAISummaryJudgeDispatchMixin,
    LegalMatterAISummaryLegalIntelligenceObserverMixin,
    LegalMatterAISummaryHostContract,
):
    """Process queued matter-summary messages and persist terminal status."""

    def process_matter_ai_summary_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Process one queued worker message created from a durable summary row."""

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
        if summary.get("status") == "superseded":
            return None
        if summary.get("status") != "pending":
            return summary

        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal matter not found",
            )
        snapshot_id = str(
            summary.get("source_snapshot_id")
            or message.get("source_snapshot_id")
            or matter.get("last_refresh_snapshot_id")
            or matter.get("import_snapshot_id")
            or ""
        ).strip()
        snapshot = (
            self.snapshot_repository.find_by_id(
                business_id,
                snapshot_id,
                include_expired=True,
            )
            if snapshot_id
            else None
        )
        if not snapshot:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal court source snapshot not found",
            )
        normalized_payload = self._normalized_payload_from_snapshot(snapshot)
        if not normalized_payload:
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal court source snapshot has no normalized payload",
            )

        base_summary = self._base_summary_for_run(business_id=business_id, summary=summary)
        source_context, full_manifest, covered_manifest = self._source_context_for_summary(
            business_id=business_id,
            matter=matter,
            summary=summary,
            base_summary=base_summary,
        )
        if not self._summary_source_hash_matches(
            summary=summary,
            normalized_payload=normalized_payload,
            full_manifest=full_manifest,
            source_context=source_context,
        ):
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary_id,
                failure_reason="Legal matter intelligence source state changed before generation",
                warnings=[
                    {
                        "code": "LEGAL_MATTER_INTELLIGENCE_SOURCE_CHANGED",
                        "message": "The source state changed before the brief worker ran. Request a fresh brief.",
                    }
                ],
            )
        return self._generate_matter_ai_summary(
            business_id=business_id,
            matter=matter,
            summary=summary,
            normalized_payload=normalized_payload,
            base_summary=base_summary,
            source_context=source_context,
            source_manifest=covered_manifest or summary.get("source_manifest") or {},
        )

    def _generate_matter_ai_summary(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        normalized_payload: dict[str, Any],
        base_summary: dict[str, Any] | None = None,
        source_context: dict[str, Any] | None = None,
        source_manifest: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Generate and persist one complete brief from verified source state."""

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
        run_id = self._request_id(business_id, operation="matter-intelligence-brief")
        generation_mode = str(summary.get("generation_mode") or "initial")
        research_policy = str(summary.get("research_policy") or "bounded_research")
        recommendation = (
            self._research_recommendation(
                base_summary=base_summary,
                source_delta=(source_context or {}).get("source_delta") or {},
                full_manifest=(source_context or {}).get("source_manifest") or {},
            )
            if base_summary
            else self._empty_research_recommendation()
        )
        matter_intelligence_packet = self._build_matter_intelligence_packet(
            matter=matter,
            normalized_payload=normalized_payload,
            generation_mode=generation_mode,
            research_policy=research_policy,
            source_context=source_context or {},
            previous_summary=base_summary,
            research_recommendation=recommendation,
        )
        current_research = self._research_for_current_run(
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=run_id,
            research_policy=research_policy,
            matter_intelligence_packet=matter_intelligence_packet,
        )
        if current_research.get("blocked"):
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=current_research.get("failure_reason") or "Legal research unavailable",
                warnings=current_research.get("warnings") or [],
            )
        if current_research:
            matter_intelligence_packet = self._build_matter_intelligence_packet(
                matter=matter,
                normalized_payload=normalized_payload,
                generation_mode=generation_mode,
                research_policy=research_policy,
                source_context=source_context or {},
                previous_summary=base_summary,
                research_recommendation=recommendation,
                current_research=current_research,
            )
        classification = self._classify_legal_summary_source(
            matter=matter,
            normalized_payload=normalized_payload,
            matter_intelligence_packet=matter_intelligence_packet,
        )
        payload = self._matter_ai_summary_ce_payload(
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=run_id,
            matter_intelligence_packet=matter_intelligence_packet,
        )
        try:
            parsed = self._extract_matter_ai_summary_with_recovery(
                payload=payload,
                run_id=run_id,
                business_id=business_id,
                matter_id=str(matter.get("matter_id") or ""),
                user_id=summary.get("generated_by") or "system:legal-matter-summary",
                generation_mode=generation_mode,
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
            research_results, research_manifest = self._research_output_for_policy(
                parsed=parsed,
                base_summary=base_summary,
                research_policy=research_policy,
                current_research=current_research,
            )
            if isinstance(current_research.get("warnings"), list):
                parsed["warnings"] = [*parsed["warnings"], *current_research.get("warnings", [])]
            source_delta = (source_context or {}).get("source_delta") if isinstance(source_context, dict) else None
            brief_change_summary = self._brief_change_summary(
                parsed=parsed,
                base_summary=base_summary,
                summary_sections=parsed["summary_sections"],
                source_delta=source_delta,
            )
            validation_result = self._evaluate_legal_summary_intelligence(
                workflow=generation_mode,
                classification=classification,
                summary_sections=parsed["summary_sections"],
                research_results=research_results,
                matter_intelligence_packet=matter_intelligence_packet,
            )
            observation = self._record_legal_intelligence_observation(
                business_id=business_id,
                matter_id=matter["matter_id"],
                summary_id=summary["summary_id"],
                workflow=generation_mode,
                generation_mode=generation_mode,
                research_policy=research_policy,
                source_packet_hash=summary.get("summary_source_hash"),
                classification=classification,
                validation_result=validation_result,
                judge_result=None,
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
                model_metadata=self._partial_research_failure_metadata(current_research),
            )
        except LegalMatterSummaryRecoveryError as exc:
            model_metadata: dict[str, Any] = dict(exc.model_metadata)
            model_metadata.update(self._partial_research_failure_metadata(current_research))
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
                model_metadata=model_metadata,
            )
        except ValueError as exc:
            model_metadata: dict[str, Any] = {"raw_response_status": "invalid_schema"}
            model_metadata.update(self._partial_research_failure_metadata(current_research))
            return self.matter_ai_summary_repository.mark_failed(
                business_id=business_id,
                summary_id=summary["summary_id"],
                failure_reason=str(exc),
                model_metadata=model_metadata,
            )

        completed = self.matter_ai_summary_repository.mark_completed(
            business_id=business_id,
            summary_id=summary["summary_id"],
            summary_sections=parsed["summary_sections"],
            research_results=research_results,
            research_manifest=research_manifest,
            brief_change_summary=brief_change_summary,
            warnings=[
                *parsed["warnings"],
                *validation_result.warnings,
            ],
            model_metadata={
                **parsed["model_metadata"],
                "ce_request_id": parsed["model_metadata"].get("ce_request_id") or run_id,
                "ce_logical_run_id": run_id,
                "summary_source_hash": summary.get("summary_source_hash"),
                "summary_input_hash": summary.get("summary_input_hash"),
                "legal_intelligence": self._legal_intelligence_metadata(
                    classification=classification,
                    validation_result=validation_result,
                    judge_result=None,
                    observation=observation,
                ),
            },
            source_manifest=source_manifest or summary.get("source_manifest") or {},
            change_log=brief_change_summary.get("change_log") if isinstance(brief_change_summary, dict) else [],
        )
        if completed:
            self.repository.mark_intelligence_brief_refreshed(business_id, matter["matter_id"], pending_count=0)
            self._dispatch_async_faithfulness_judge(
                business_id=business_id,
                matter=matter,
                summary=summary,
                completed_summary=completed,
                generation_mode=generation_mode,
                research_policy=research_policy,
                summary_sections=parsed["summary_sections"],
                brief_change_summary=brief_change_summary,
                matter_intelligence_packet=matter_intelligence_packet,
                base_summary=base_summary,
                research_results=research_results,
                observation=observation,
            )
            return completed
        latest = self.matter_ai_summary_repository.find_by_id(
            business_id=business_id,
            summary_id=summary["summary_id"],
        )
        logger.info(
            "Legal matter intelligence completion skipped because run state changed",
            component="LegalMatterService",
            operation="generate_matter_ai_summary",
            business_id=business_id,
            matter_id=matter.get("matter_id"),
            summary_id=summary.get("summary_id"),
            latest_status=(latest or {}).get("status"),
            generation_mode=generation_mode,
            research_policy=research_policy,
        )
        return None
