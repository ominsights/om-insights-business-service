"""UI display contract for Legal matter intelligence briefs."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import (
    LegalMatterIntelligenceBrief,
    LegalMatterIntelligenceResponse,
    LegalMatterIntelligenceStatus,
)
from services.verticals.legal.matters.summary.display.authorities import (
    LegalMatterIntelligenceAuthoritiesDisplayMixin,
)
from services.verticals.legal.matters.summary.display.items import LegalMatterIntelligenceItemsDisplayMixin
from services.verticals.legal.matters.summary.display.sources import LegalMatterIntelligenceSourcesDisplayMixin
from services.verticals.legal.matters.summary.display.utils import LegalMatterIntelligenceDisplayUtilsMixin
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.matters.trust_notices import (
    legal_public_notice_from_failure,
    legal_public_notice_from_warning,
)
from services.verticals.legal.matters.trust_notices.codes import LEGAL_MATTER_SUMMARY_STALE
from services.verticals.legal.policies.matter_summary_temporal_truth import apply_matter_summary_temporal_guard


class LegalMatterAISummaryDisplayMixin(
    LegalMatterIntelligenceItemsDisplayMixin,
    LegalMatterIntelligenceAuthoritiesDisplayMixin,
    LegalMatterIntelligenceSourcesDisplayMixin,
    LegalMatterIntelligenceDisplayUtilsMixin,
    LegalMatterAISummaryHostContract,
):
    """Build the browser-facing matter intelligence read model."""

    def get_matter_ai_summary_latest(self, *, business_id: str, matter_id: str) -> dict[str, Any]:
        if not self.matter_ai_summary_repository:
            raise ValueError("Legal matter AI summary repository is not configured")
        matter = self._get_matter_or_raise(business_id, matter_id)
        refresh = self.get_matter_ai_summary_status(business_id=business_id, matter_id=matter_id)
        latest_completed = self.matter_ai_summary_repository.find_latest_completed(
            business_id=business_id,
            matter_id=matter_id,
        )
        display_summary = latest_completed or self.matter_ai_summary_repository.find_latest_stale(
            business_id=business_id,
            matter_id=matter_id,
        )
        latest_run = self.matter_ai_summary_repository.find_latest(
            business_id=business_id,
            matter_id=matter_id,
            include_stale=False,
        )
        response = LegalMatterIntelligenceResponse(
            brief=self._matter_intelligence_brief(display_summary, matter=matter) if display_summary else None,
            status=self._matter_intelligence_status(latest_run, display_summary),
            refresh=refresh,
        )
        return response.model_dump(mode="json")

    def _matter_intelligence_status(
        self,
        latest_run: dict[str, Any] | None,
        display_summary: dict[str, Any] | None,
    ) -> LegalMatterIntelligenceStatus:
        if not latest_run:
            return LegalMatterIntelligenceStatus(run_status="none")
        status = str(latest_run.get("status") or "none")
        display_status = str((display_summary or {}).get("status") or "").strip()
        run_status = "none"
        if status == "pending":
            run_status = "queued" if latest_run.get("queued_at") else "pending"
        elif status in {"completed", "failed"}:
            run_status = status
        refresh_failure_notice = None
        refresh_failed_at = None
        failure_notice = legal_public_notice_from_failure(latest_run.get("failure_reason"))
        if status == "failed" and display_summary:
            refresh_failure_notice = failure_notice
            refresh_failed_at = latest_run.get("completed_at") or latest_run.get("updated_at")
            failure_notice = None
            if display_status in {"completed", "stale", "superseded"}:
                run_status = "completed"
        return LegalMatterIntelligenceStatus(
            run_status=run_status,
            latest_summary_id=(display_summary or {}).get("summary_id"),
            active_summary_id=latest_run.get("summary_id"),
            active_run_status=("queued" if status == "pending" and latest_run.get("queued_at") else status)
            if status in {"pending", "completed", "failed"}
            else None,
            failure_notice=failure_notice,
            refresh_failure_notice=refresh_failure_notice,
            refresh_failed_at=refresh_failed_at,
            queued_at=latest_run.get("queued_at"),
            started_at=latest_run.get("started_at"),
            completed_at=latest_run.get("completed_at"),
            updated_at=latest_run.get("updated_at"),
        )

    def _matter_intelligence_brief(
        self,
        summary: dict[str, Any],
        *,
        matter: dict[str, Any] | None = None,
    ) -> LegalMatterIntelligenceBrief:
        sections = summary.get("summary_sections") if isinstance(summary.get("summary_sections"), dict) else {}
        temporal_warnings: list[dict[str, Any]] = []
        if matter:
            sections, temporal_warnings = apply_matter_summary_temporal_guard(
                summary_sections=sections,
                matter_facts=matter,
            )
        sources = self._matter_intelligence_sources(sections, summary.get("source_manifest"))
        authority_cards = self._matter_intelligence_authority_cards(
            sections=sections,
            research_results=summary.get("research_results"),
        )
        return LegalMatterIntelligenceBrief(
            summary_id=str(summary["summary_id"]),
            matter_id=str(summary["matter_id"]),
            generated_at=summary.get("completed_at"),
            generation_mode=summary.get("generation_mode") or "initial",
            refresh_reason=summary.get("refresh_reason") or "initial_import",
            one_line_takeaway=self._clean_text(sections.get("one_line_takeaway")),
            current_position=self._clean_text(sections.get("current_status")),
            client_position=self._clean_text(sections.get("client_position")),
            case_overview=self._clean_text(sections.get("case_overview")),
            key_issues=self._matter_intelligence_items(sections.get("key_issues")),
            risks_to_watch=self._matter_intelligence_items(sections.get("risk_flags")),
            lawyer_attention_points=self._matter_intelligence_items(sections.get("lawyer_attention_points")),
            missing_materials=self._matter_intelligence_items(sections.get("missing_materials")),
            authorities_to_verify=self._matter_intelligence_authorities(
                sections=sections,
                research_results=summary.get("research_results"),
            ),
            authority_cards=authority_cards,
            supporting_law=self._clean_text(sections.get("precedent_summary")),
            checked_material_summary=self._checked_material_summary(sources),
            sources_checked=sources,
            change_log=self._matter_intelligence_change_log(summary.get("change_log")),
            change_summary=self._matter_intelligence_change_summary(summary),
            warnings=self._matter_intelligence_warnings(summary, extra_warnings=temporal_warnings),
            source_count=len(sources),
        )

    def _matter_intelligence_warnings(
        self,
        summary: dict[str, Any],
        *,
        extra_warnings: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        warnings = [
            notice
            for warning in [*(summary.get("warnings") or []), *(extra_warnings or [])]
            if (notice := legal_public_notice_from_warning(warning))
        ]
        if summary.get("status") == "stale":
            stale_notice = legal_public_notice_from_warning({"code": LEGAL_MATTER_SUMMARY_STALE})
            if stale_notice:
                warnings.append(stale_notice)
        deduped: list[dict[str, Any]] = []
        seen_codes: set[str] = set()
        for warning in warnings:
            code = str(warning.get("code") or "").strip()
            if code and code in seen_codes:
                continue
            if code:
                seen_codes.add(code)
            deduped.append(warning)
        return deduped
