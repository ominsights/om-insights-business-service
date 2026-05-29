"""Candidate-rule generation for Legal intelligence observations.

Candidates are review-only records. They are never loaded into prompts, KB,
normalization, or Mongo rules automatically. The monthly production loop should
promote a candidate only after repeated source-checkable evidence shows the
pattern is stable and low-noise.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal import LegalFaithfulnessJudgeResult, LegalIntelligenceEvaluationResult


class LegalIntelligenceRuleCandidateGenerator:
    """Generate review-only rule candidates from deterministic and judge findings."""

    def candidates_from_evaluation(
        self,
        *,
        evaluation: LegalIntelligenceEvaluationResult | None,
        judge_result: LegalFaithfulnessJudgeResult | None = None,
        source_observation_id: str | None = None,
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        for finding in (evaluation.findings if evaluation else []):
            candidates.append(
                {
                    "candidate_rule_id": self._candidate_id(
                        finding_type=finding.finding_type,
                        marker=finding.marker,
                        source_rule_id=finding.rule_id,
                    ),
                    "source_observation_id": source_observation_id,
                    "finding_type": finding.finding_type,
                    "suggested_rule_type": "claim_pattern",
                    "suggested_template": finding.suggested_rule_template,
                    "claim_markers": [finding.marker] if finding.marker else [],
                    "source_requirements": {},
                    "sample_claim_text": finding.claim_text,
                    "sample_source_refs": finding.source_refs_examined,
                    "suggested_status": "candidate",
                    "reason": finding.reason,
                    "source_rule_id": finding.rule_id,
                }
            )
        for finding in (judge_result.findings if judge_result else []):
            candidates.append(
                {
                    "candidate_rule_id": self._candidate_id(
                        finding_type=finding.finding_type,
                        marker=finding.claim_text,
                        source_rule_id="judge",
                    ),
                    "source_observation_id": source_observation_id,
                    "finding_type": finding.finding_type,
                    "suggested_rule_type": "judge_candidate",
                    "suggested_template": finding.suggested_rule_template,
                    "claim_markers": [finding.claim_text] if finding.claim_text else [],
                    "source_requirements": {},
                    "sample_claim_text": finding.claim_text,
                    "sample_source_refs": finding.source_refs_examined,
                    "suggested_status": "candidate",
                    "reason": finding.reason,
                }
            )
        return candidates

    def candidates_from_validation(self, validation: LegalIntelligenceEvaluationResult) -> list[dict[str, Any]]:
        """Compatibility wrapper for older tests/callers."""

        return self.candidates_from_evaluation(evaluation=validation)

    def _candidate_id(self, *, finding_type: str, marker: str, source_rule_id: str) -> str:
        slug = "_".join(str(marker or finding_type or "finding").lower().split())[:80]
        return f"candidate:{source_rule_id}:{finding_type}:{slug}"
