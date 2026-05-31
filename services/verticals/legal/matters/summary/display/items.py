"""Display projection for brief items and change summaries."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import (
    LegalMatterIntelligenceChange,
    LegalMatterIntelligenceChangeSummary,
    LegalMatterIntelligenceItem,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligenceItemsDisplayMixin(LegalMatterAISummaryHostContract):
    """Convert CE section lists into stable browser-facing item models."""

    def _matter_intelligence_items(self, value: Any) -> list[LegalMatterIntelligenceItem]:
        values = value if isinstance(value, list) else ([value] if value not in (None, "", [], {}) else [])
        result: list[LegalMatterIntelligenceItem] = []
        for item in values:
            if isinstance(item, dict):
                source_refs = self._source_ref_values(item.get("source_refs"))
                text = self._clean_text(
                    item.get("text") or item.get("detail") or item.get("label") or item.get("value")
                )
                label = self._clean_text(item.get("label"))
                detail = self._clean_text(item.get("detail"))
                if not text:
                    continue
                result.append(
                    LegalMatterIntelligenceItem(
                        text=text,
                        label=label,
                        detail=detail,
                        severity=self._clean_text(item.get("severity")),
                        source_refs=source_refs,
                        stable_key=self._clean_text(item.get("stable_key")),
                        resolution_status=self._clean_text(item.get("resolution_status")),
                        why_it_matters=self._clean_text(
                            item.get("why_it_matters") or item.get("why_it_matters_to_lawyer")
                        ),
                        source_label=self._clean_text(
                            item.get("source_label") or item.get("source") or self._source_ref_label(source_refs)
                        ),
                        source_url=self._safe_source_url(
                            item.get("source_url") or item.get("url") or self._source_ref_url(source_refs)
                        ),
                        provider=self._clean_text(item.get("provider") or item.get("source_provider")),
                        display_rank=self._display_rank(item.get("display_rank")),
                        below_display_cap=bool(item.get("below_display_cap")),
                        display_reason=self._clean_text(item.get("display_reason")),
                        change_status=self._clean_text(item.get("change_status")),
                        change_reason=self._clean_text(item.get("change_reason")),
                        changed_at=self._parse_datetime(item.get("changed_at")),
                        resolved_at=self._parse_datetime(item.get("resolved_at")),
                        resolved_reason=self._clean_text(item.get("resolved_reason")),
                        resolved_source_refs=self._source_ref_values(item.get("resolved_source_refs")),
                    )
                )
                continue
            text = self._clean_text(item)
            if text:
                result.append(LegalMatterIntelligenceItem(text=text))
        return sorted(result, key=lambda item: self._rank_sort_key(item.display_rank))

    def _matter_intelligence_change_log(self, value: Any) -> list[LegalMatterIntelligenceChange]:
        changes: list[LegalMatterIntelligenceChange] = []
        for item in value or []:
            if not isinstance(item, dict):
                continue
            section = self._clean_text(item.get("section"))
            if not section:
                continue
            changes.append(
                LegalMatterIntelligenceChange(
                    section=section,
                    operation=self._clean_text(item.get("operation")),
                    stable_key=self._clean_text(item.get("stable_key")),
                    reason=self._clean_text(item.get("reason")),
                    source_refs=self._source_ref_values(item.get("source_refs")),
                )
            )
        return changes[:20]

    def _matter_intelligence_change_summary(self, summary: dict[str, Any]) -> LegalMatterIntelligenceChangeSummary:
        brief_change_summary = summary.get("brief_change_summary")
        if isinstance(brief_change_summary, dict) and brief_change_summary:
            update_scope = self._clean_text(brief_change_summary.get("update_scope"))
            if update_scope == "initial":
                return LegalMatterIntelligenceChangeSummary(
                    update_scope=update_scope,
                    headline=self._clean_text(brief_change_summary.get("headline")),
                    total_changes=0,
                )
            changed_sections = [
                str(item) for item in brief_change_summary.get("changed_sections") or [] if str(item).strip()
            ]
            preserved_sections = [
                str(item) for item in brief_change_summary.get("preserved_sections") or [] if str(item).strip()
            ]
            return LegalMatterIntelligenceChangeSummary(
                update_scope=update_scope,
                headline=self._clean_text(brief_change_summary.get("headline")),
                total_changes=len(changed_sections),
                risk_changes=1 if "risk_flags" in changed_sections else 0,
                attention_changes=1 if "lawyer_attention_points" in changed_sections else 0,
                issue_changes=1 if "key_issues" in changed_sections else 0,
                source_ref_changes=1 if "source_refs" in changed_sections else 0,
                no_safe_changes=brief_change_summary.get("update_scope") == "none",
                no_safe_changes_message=(
                    "Brief refreshed. No material changes from the previous version."
                    if brief_change_summary.get("update_scope") == "none"
                    else None
                ),
                changed_sections=changed_sections,
                stable_sections_preserved=preserved_sections,
            )
        changes = self._matter_intelligence_change_log(summary.get("change_log"))
        section_counts: dict[str, int] = {}
        for change in changes:
            section_counts[change.section] = section_counts.get(change.section, 0) + 1
        raw_response_status = ""
        model_metadata = summary.get("model_metadata")
        if isinstance(model_metadata, dict):
            raw_response_status = self._clean_text(model_metadata.get("raw_response_status")) or ""
        no_safe_changes = not changes and raw_response_status == "no_source_backed_changes"
        return LegalMatterIntelligenceChangeSummary(
            total_changes=len(changes),
            risk_changes=section_counts.get("risk_flags", 0),
            attention_changes=section_counts.get("lawyer_attention_points", 0),
            issue_changes=section_counts.get("key_issues", 0),
            source_ref_changes=section_counts.get("source_refs", 0),
            no_safe_changes=no_safe_changes,
            no_safe_changes_message=(
                "Reviewed the new source material. No safe source-backed summary changes were found."
                if no_safe_changes
                else None
            ),
            stable_sections_preserved=[],
        )
