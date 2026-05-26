"""Facade for Legal court intelligence classification and guards."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import (
    LegalCourtPayloadClassification,
    LegalReferenceContext,
    LegalSpecificityValidationResult,
)
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.intelligence.classifier import LegalCourtPayloadClassifier
from services.verticals.legal.intelligence.observation_writer import LegalIntelligenceObservationWriter
from services.verticals.legal.intelligence.reference_clarity import LegalCourtReferenceClarityBuilder
from services.verticals.legal.intelligence.rule_candidate_generator import (
    LegalIntelligenceRuleCandidateGenerator,
)
from services.verticals.legal.intelligence.rule_registry import LegalIntelligenceRuleRegistry
from services.verticals.legal.intelligence.specificity_guard import LegalSpecificityGuard


class LegalCourtIntelligenceService:
    """Legal-owned deterministic layer around summary workflows."""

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
        mode = str(getattr(self.settings, "legal_intelligence_post_validation_mode", "enforce") or "observe")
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
    ) -> LegalSpecificityValidationResult:
        if not self.post_enabled:
            return LegalSpecificityValidationResult(mode="observe", valid=True, action="pass")
        guard = LegalSpecificityGuard(
            mode=self.validation_mode,
            enabled_rule_ids=self._enabled_hard_guard_rule_ids(),
        )
        return guard.validate_summary_sections(
            summary_sections=summary_sections,
            classification=classification,
            research_results=research_results,
            workflow=workflow,
        )

    def filter_enrichment_patch(
        self,
        *,
        patch: dict[str, Any],
        classification: LegalCourtPayloadClassification | dict[str, Any] | None,
        matter_source_packet: dict[str, Any],
        support_payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], LegalSpecificityValidationResult]:
        if not self.post_enabled:
            return patch, LegalSpecificityValidationResult(mode="observe", valid=True, action="pass")
        guard = LegalSpecificityGuard(
            mode=self.validation_mode,
            enabled_rule_ids=self._enabled_hard_guard_rule_ids(),
        )
        return guard.filter_patch_operations(
            patch=patch,
            classification=classification,
            matter_source_packet=matter_source_packet,
            support_payload=support_payload,
        )

    def record_observation(
        self,
        *,
        business_id: str,
        matter_id: str,
        workflow: str,
        summary_id: str | None,
        classification: LegalCourtPayloadClassification | None,
        validation_result: LegalSpecificityValidationResult | None,
    ) -> dict[str, Any] | None:
        if self.kill_all:
            return None
        candidate_rules = (
            self.candidate_generator.candidates_from_validation(validation_result)
            if validation_result
            else []
        )
        return self.observation_writer.record(
            business_id=business_id,
            matter_id=matter_id,
            workflow=workflow,
            summary_id=summary_id,
            classification=classification,
            validation_result=validation_result,
            candidate_rules=candidate_rules,
        )

    def compact_metadata(
        self,
        *,
        classification: LegalCourtPayloadClassification | None,
        validation_result: LegalSpecificityValidationResult | None,
        observation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self.kill_all:
            return {"enabled": False, "kill_switch": True}
        return {
            "enabled": True,
            "classification_id": classification.classification_id if classification else None,
            "observation_id": (observation or {}).get("observation_id"),
            "validation_mode": validation_result.mode if validation_result else self.validation_mode,
            "validation_status": validation_result.action if validation_result else "not_run",
            "rule_hit_count": len(validation_result.rule_hits) if validation_result else 0,
            "rejected_patch_count": len(validation_result.rejected_patch_indices) if validation_result else 0,
            "source_coverage_level": (
                classification.source_coverage.coverage_level if classification else None
            ),
        }

    def _enabled_hard_guard_rule_ids(self) -> set[str]:
        statuses = {"observe", "warn", "enforce"}
        if self.validation_mode == "warn":
            statuses = {"warn", "enforce"}
        elif self.validation_mode == "enforce":
            statuses = {"enforce"}
        return {
            rule.rule_id
            for rule in self.rule_registry.rules_for_status(
                statuses,
                bypass_cache=self.kill_all,
            )
            if rule.rule_type == "hard_guard"
        }
