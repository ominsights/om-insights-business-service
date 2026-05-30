"""Facade for Legal court intelligence classification and observations."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import (
    LegalCourtPayloadClassification,
    LegalFaithfulnessJudgeResult,
    LegalIntelligenceEvaluationResult,
    LegalReferenceContext,
)
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.intelligence.classification import LegalCourtPayloadClassifier
from services.verticals.legal.intelligence.observations.candidate_generator import (
    LegalIntelligenceRuleCandidateGenerator,
)
from services.verticals.legal.intelligence.observations.writer import LegalIntelligenceObservationWriter
from services.verticals.legal.intelligence.reference_clarity import LegalCourtReferenceClarityBuilder
from services.verticals.legal.intelligence.rules.interpreter import LegalIntelligenceRuleInterpreter
from services.verticals.legal.intelligence.rules.registry import LegalIntelligenceRuleRegistry


class LegalCourtIntelligenceService:
    """Legal-owned observe-first layer around summary workflows.

    The service does not decide whether an AI brief can be persisted. It records
    source-checkable observations so repeated real-world drift can be promoted
    deliberately into normalizer, packet, source-view, or rule changes.
    """

    def __init__(
        self,
        *,
        settings: LegalVerticalSettings,
        rule_registry: LegalIntelligenceRuleRegistry,
        observation_writer: LegalIntelligenceObservationWriter,
        classifier: LegalCourtPayloadClassifier | None = None,
        reference_clarity_builder: LegalCourtReferenceClarityBuilder | None = None,
        candidate_generator: LegalIntelligenceRuleCandidateGenerator | None = None,
    ):
        self.settings = settings
        self.rule_registry = rule_registry
        self.observation_writer = observation_writer
        self.classifier = classifier or LegalCourtPayloadClassifier()
        self.reference_clarity_builder = reference_clarity_builder or LegalCourtReferenceClarityBuilder()
        self.candidate_generator = candidate_generator or LegalIntelligenceRuleCandidateGenerator()

    @property
    def kill_all(self) -> bool:
        return bool(getattr(self.settings, "legal_intelligence_kill_all", False))

    @property
    def pre_enabled(self) -> bool:
        return bool(getattr(self.settings, "legal_intelligence_pre_classification_enabled", True)) and not self.kill_all

    @property
    def post_enabled(self) -> bool:
        return bool(getattr(self.settings, "legal_intelligence_post_validation_enabled", True)) and not self.kill_all

    @property
    def validation_mode(self) -> str:
        mode = str(getattr(self.settings, "legal_intelligence_post_validation_mode", "observe") or "observe")
        return mode if mode in {"observe", "warn", "enforce"} else "observe"

    def classify_court_payload(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> LegalCourtPayloadClassification | None:
        if not self.pre_enabled:
            return None
        classification = self.classifier.classify(matter=matter, normalized_payload=normalized_payload)
        reference_context = self.build_reference_context(
            matter=matter,
            normalized_payload=normalized_payload,
        )
        if reference_context:
            classification.reference_context = reference_context.model_dump(mode="json")
        return classification

    def build_reference_context(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> LegalReferenceContext | None:
        if not self.pre_enabled:
            return None
        return self.reference_clarity_builder.build(matter=matter, normalized_payload=normalized_payload)

    def validate_summary_sections(
        self,
        *,
        summary_sections: dict[str, Any],
        classification: LegalCourtPayloadClassification | dict[str, Any] | None,
        research_results: dict[str, Any] | None,
        workflow: str,
        matter_intelligence_packet: dict[str, Any] | None = None,
    ) -> LegalIntelligenceEvaluationResult:
        if not self.post_enabled:
            return LegalIntelligenceEvaluationResult(mode="observe", valid=True, action="pass")
        evaluator = LegalIntelligenceRuleInterpreter(
            mode=self.validation_mode,
            rules=self._evaluation_rules(),
        )
        return evaluator.evaluate_summary_sections(
            summary_sections=summary_sections,
            classification=classification,
            research_results=research_results,
            workflow=workflow,
            matter_intelligence_packet=matter_intelligence_packet,
        )

    def record_observation(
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
    ) -> dict[str, Any] | None:
        if self.kill_all:
            return None
        candidate_rules = self.candidate_generator.candidates_from_evaluation(
            evaluation=validation_result,
            judge_result=judge_result,
        )
        return self.observation_writer.record(
            business_id=business_id,
            matter_id=matter_id,
            workflow=workflow,
            summary_id=summary_id,
            classification=classification,
            validation_result=validation_result,
            judge_result=judge_result,
            source_packet_hash=source_packet_hash,
            generation_mode=generation_mode,
            research_policy=research_policy,
            candidate_rules=candidate_rules,
        )

    def attach_judge_result_to_observation(
        self,
        *,
        observation_id: str | None,
        judge_result: LegalFaithfulnessJudgeResult,
    ) -> dict[str, Any] | None:
        """Patch async judge findings onto the original observe-only record."""

        if not observation_id or self.kill_all:
            return None
        repository = getattr(self.observation_writer, "repository", None)
        if not repository or not hasattr(repository, "patch_observation_judge_result"):
            return None
        candidate_rules = self.candidate_generator.candidates_from_evaluation(
            evaluation=None,
            judge_result=judge_result,
        )
        return repository.patch_observation_judge_result(
            observation_id=observation_id,
            judge_findings=[finding.model_dump(mode="json") for finding in judge_result.findings],
            judge_verdict=judge_result.faithfulness_verdict,
            judge_metadata=judge_result.judge_metadata,
            candidate_rules=candidate_rules,
        )

    def compact_metadata(
        self,
        *,
        classification: LegalCourtPayloadClassification | None,
        validation_result: LegalIntelligenceEvaluationResult | None,
        judge_result: LegalFaithfulnessJudgeResult | None = None,
        observation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self.kill_all:
            return {"enabled": False, "kill_switch": True}
        judge_findings = judge_result.findings if judge_result else []
        rule_findings = validation_result.findings if validation_result else []
        high_count = len(
            [item for item in [*rule_findings, *judge_findings] if getattr(item, "severity", None) == "high"]
        )
        return {
            "enabled": True,
            "classification_id": classification.classification_id if classification else None,
            "observation_id": (observation or {}).get("observation_id"),
            "validation_mode": validation_result.mode if validation_result else self.validation_mode,
            "evaluation_status": validation_result.evaluation_status if validation_result else "not_run",
            "rule_finding_count": len(rule_findings),
            "judge_verdict": judge_result.faithfulness_verdict if judge_result else None,
            "judge_finding_count": len(judge_findings),
            "judge_metadata": judge_result.judge_metadata if judge_result else {},
            "high_severity_count": high_count,
            "source_coverage_level": (
                classification.source_coverage.coverage_level if classification else None
            ),
        }

    def _evaluation_rules(self):
        statuses = {"observe", "warn", "enforce"}
        return self.rule_registry.rules_for_status(statuses, bypass_cache=self.kill_all)
