"""Candidate-rule generation for Legal intelligence observations."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import LegalSpecificityValidationResult


class LegalIntelligenceRuleCandidateGenerator:
    """Generate review-only rule candidates from guard violations."""

    def candidates_from_validation(self, validation: LegalSpecificityValidationResult) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        for violation in validation.violations:
            candidates.append(
                {
                    "candidate_rule_id": f"candidate:{violation.rule_id}:{violation.marker.lower().replace(' ', '_')}",
                    "source_rule_id": violation.rule_id,
                    "marker": violation.marker,
                    "section": violation.section,
                    "suggested_status": "observe",
                    "reason": violation.reason,
                }
            )
        return candidates
