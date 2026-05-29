"""Legal-specific summary validation hooks for intelligence worker runs.

The worker can operate without the optional Legal intelligence validator, but
when present this module records classification and specificity observations
before a summary becomes durable.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummarySpecificityMixin(LegalMatterAISummaryHostContract):
    """Run optional Legal intelligence classification and specificity validation."""

    def _legal_intelligence_classification_from_packet(self, matter_intelligence_packet: dict[str, Any]):
        payload = (
            ((matter_intelligence_packet.get("provider_evidence") or {}).get("legal_intelligence"))
            if isinstance(matter_intelligence_packet, dict)
            else None
        )
        if not payload:
            return None
        from models.verticals.legal import LegalCourtPayloadClassification

        return LegalCourtPayloadClassification.model_validate(payload)

    def _classify_legal_summary_source(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
        matter_intelligence_packet: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if legal_intelligence:
            classification = legal_intelligence.classify_court_payload(
                matter=matter,
                normalized_payload=normalized_payload,
            )
            if classification:
                return classification
        return self._legal_intelligence_classification_from_packet(matter_intelligence_packet)

    def _validate_legal_summary_specificity(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_id: str,
        workflow: str,
        classification,
        summary_sections: dict[str, Any],
        research_results: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            from models.verticals.legal import LegalSpecificityValidationResult

            return LegalSpecificityValidationResult(mode="observe", valid=True, action="pass")
        result = legal_intelligence.validate_summary_sections(
            summary_sections=summary_sections,
            classification=classification,
            research_results=research_results,
            workflow=workflow,
        )
        legal_intelligence.record_observation(
            business_id=business_id,
            matter_id=matter_id,
            workflow=workflow,
            summary_id=summary_id,
            classification=classification,
            validation_result=result,
        )
        return result

    def _legal_intelligence_metadata(self, *, classification, validation_result) -> dict[str, Any]:
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            return {"enabled": False}
        return legal_intelligence.compact_metadata(
            classification=classification,
            validation_result=validation_result,
        )
