"""Observation writer for Legal intelligence learning loop.

Observation rows are internal QA evidence. They are not KB entries and they do
not change matter facts, source ledgers, prompts, or rule policy by themselves.
The useful future loop is to aggregate repeated findings from real CNR imports,
then deliberately improve the normalizer, source view, intelligence packet, or
fixed rule templates with reviewed fixtures.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from models.verticals.legal import (
    LegalCourtPayloadClassification,
    LegalFaithfulnessJudgeResult,
    LegalIntelligenceEvaluationResult,
)

logger = StructuredLogger.get_logger("business-service.legal.intelligence")


class LegalIntelligenceObservationWriter:
    """Best-effort persistence for intelligence observations."""

    def __init__(self, *, repository: Any | None = None):
        self.repository = repository

    def record(
        self,
        *,
        business_id: str,
        matter_id: str,
        workflow: str,
        summary_id: str | None,
        classification: LegalCourtPayloadClassification | None,
        validation_result: LegalIntelligenceEvaluationResult | None,
        judge_result: LegalFaithfulnessJudgeResult | None = None,
        source_packet_hash: str | None = None,
        generation_mode: str = "initial",
        research_policy: str = "bounded_research",
        candidate_rules: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        if not self.repository:
            return None
        classification_payload = classification.model_dump(mode="json") if classification else {}
        validation_payload = validation_result.model_dump(mode="json") if validation_result else {}
        judge_payload = judge_result.model_dump(mode="json") if judge_result else {}
        deterministic_findings = validation_payload.get("findings") or []
        judge_findings = judge_payload.get("findings") or []
        rule_hits = [
            *(classification_payload.get("rule_hits") or []),
            *(validation_payload.get("rule_hits") or []),
        ]
        source_coverage = classification_payload.get("source_coverage") or {}
        try:
            return self.repository.record_observation(
                business_id=business_id,
                matter_id=matter_id,
                workflow=workflow,
                summary_id=summary_id,
                source_packet_hash=source_packet_hash,
                generation_mode=generation_mode,
                research_policy=research_policy,
                classification=classification_payload,
                validation_result=validation_payload,
                deterministic_findings=deterministic_findings,
                judge_findings=judge_findings,
                judge_verdict=judge_payload.get("faithfulness_verdict"),
                judge_metadata=(
                    judge_payload.get("judge_metadata")
                    if isinstance(judge_payload.get("judge_metadata"), dict)
                    else {}
                ),
                rule_hits=rule_hits,
                source_coverage=source_coverage,
                candidate_rules=candidate_rules or [],
            )
        except Exception as exc:
            logger.warning(
                "Could not record Legal intelligence observation",
                component="LegalIntelligenceObservationWriter",
                operation="record",
                business_id=business_id,
                matter_id=matter_id,
                summary_id=summary_id,
                error_type=type(exc).__name__,
            )
            return None
