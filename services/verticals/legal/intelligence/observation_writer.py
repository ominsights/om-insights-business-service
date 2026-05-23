"""Observation writer for Legal intelligence learning loop."""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from models.verticals.legal import LegalCourtPayloadClassification, LegalSpecificityValidationResult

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
        validation_result: LegalSpecificityValidationResult | None,
        candidate_rules: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        if not self.repository:
            return None
        classification_payload = classification.model_dump(mode="json") if classification else {}
        validation_payload = validation_result.model_dump(mode="json") if validation_result else {}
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
                classification=classification_payload,
                validation_result=validation_payload,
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
