"""Legal-specific summary QA hooks for intelligence worker runs.

The worker can operate without the optional Legal intelligence validator, but
when present this module records observe-first deterministic and LLM judge
observations before a summary becomes durable. These observations do not block
persistence. They are the reinforcement loop for improving trusted facts,
source packets, and deterministic rules after real users expose repeated drift.
"""

from __future__ import annotations

from typing import Any

from models.billing_entitlements.enums import PlanCode
from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.intelligence.judges.ce_request import (
    build_faithfulness_judge_packet,
    build_faithfulness_judge_payload,
)
from services.verticals.legal.intelligence.judges.ce_response import (
    faithfulness_judge_unavailable,
    parse_faithfulness_judge_response,
)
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

    def _run_legal_faithfulness_judge(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        generation_mode: str,
        research_policy: str,
        summary_sections: dict[str, Any],
        brief_change_summary: dict[str, Any],
        matter_intelligence_packet: dict[str, Any],
        base_summary: dict[str, Any] | None,
        research_results: dict[str, Any],
        run_id: str,
    ):
        if not bool(getattr(self.settings, "legal_intelligence_faithfulness_judge_enabled", True)):
            return None
        if not self.context_engine_adapter:
            return faithfulness_judge_unavailable(
                source_packet_hash=summary.get("summary_source_hash"),
                reason="Context Engine adapter is not configured",
            )
        judge_packet = build_faithfulness_judge_packet(
            summary_id=str(summary.get("summary_id") or ""),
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
        judge_run_id = f"{run_id}:faithfulness-judge"
        payload = build_faithfulness_judge_payload(
            business_id=business_id,
            user_id=summary.get("generated_by") or "system:legal-matter-summary",
            matter_id=str(matter.get("matter_id") or ""),
            project_id=matter.get("linked_project_id"),
            run_id=judge_run_id,
            judge_packet=judge_packet,
            tier=self._ce_tier_for_plan(PlanCode.FREE),
            token_budget=self.derive_token_budget(PlanCode.FREE, "matter_ai_summary"),
            timeout_seconds=self.settings.matter_ai_summary_ce_timeout_seconds,
        )
        try:
            ce_response = self.context_engine_adapter.extract_structured(payload, request_id=judge_run_id)
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            return faithfulness_judge_unavailable(
                source_packet_hash=summary.get("summary_source_hash"),
                reason=str(exc),
            )
        return parse_faithfulness_judge_response(
            ce_response,
            source_packet_hash=summary.get("summary_source_hash"),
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

    def _legal_intelligence_judge_warnings(self, judge_result) -> list[dict[str, Any]]:
        if not judge_result:
            return []
        warnings: list[dict[str, Any]] = []
        for finding in getattr(judge_result, "findings", []) or []:
            if getattr(finding, "severity", None) != "high":
                continue
            warnings.append(
                {
                    "code": "LEGAL_INTELLIGENCE_FAITHFULNESS_OBSERVATION",
                    "message": (
                        finding.reason
                        or "Legal intelligence faithfulness judge recorded a high-severity finding."
                    ),
                    "severity": "high",
                    "finding_type": finding.finding_type,
                    "section": finding.section,
                }
            )
        return warnings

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
