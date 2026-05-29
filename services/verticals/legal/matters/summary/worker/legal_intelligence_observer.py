"""Synchronous Legal intelligence observer for summary worker runs.

The worker can operate without the optional Legal intelligence validator, but
when present this module records deterministic observe-first findings before a
summary becomes durable. It is synchronous because it is cheap and catches
product-safety wording, but it must not block summary persistence. The LLM
faithfulness judge runs async after completion because it is QA evidence, not
the lawyer-facing value in v1.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryLegalIntelligenceObserverMixin(LegalMatterAISummaryHostContract):
    """Run optional Legal intelligence classification and observe-only checks."""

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

    def _evaluate_legal_summary_intelligence(
        self,
        *,
        workflow: str,
        classification,
        summary_sections: dict[str, Any],
        research_results: dict[str, Any],
        matter_intelligence_packet: dict[str, Any],
    ):
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            from models.verticals.legal import LegalIntelligenceEvaluationResult

            return LegalIntelligenceEvaluationResult(mode="observe", valid=True, action="pass")
        return legal_intelligence.validate_summary_sections(
            summary_sections=summary_sections,
            classification=classification,
            research_results=research_results,
            workflow=workflow,
            matter_intelligence_packet=matter_intelligence_packet,
        )

    def _record_legal_intelligence_observation(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_id: str,
        workflow: str,
        generation_mode: str,
        research_policy: str,
        source_packet_hash: str | None,
        classification,
        validation_result,
        judge_result,
    ) -> dict[str, Any] | None:
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            return None
        return legal_intelligence.record_observation(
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
        )

    def _legal_intelligence_metadata(
        self,
        *,
        classification,
        validation_result,
        judge_result=None,
        observation=None,
    ) -> dict[str, Any]:
        legal_intelligence = getattr(self, "legal_intelligence", None)
        if not legal_intelligence:
            return {"enabled": False}
        return legal_intelligence.compact_metadata(
            classification=classification,
            validation_result=validation_result,
            judge_result=judge_result,
            observation=observation,
        )
