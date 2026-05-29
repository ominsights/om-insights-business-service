"""UI display contract for Legal matter intelligence briefs."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from models.verticals.legal import (
    LegalMatterIntelligenceAuthority,
    LegalMatterIntelligenceBrief,
    LegalMatterIntelligenceChange,
    LegalMatterIntelligenceChangeSummary,
    LegalMatterIntelligenceItem,
    LegalMatterIntelligenceResponse,
    LegalMatterIntelligenceSource,
    LegalMatterIntelligenceStatus,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.policies.matter_summary_temporal_truth import apply_matter_summary_temporal_guard


class LegalMatterAISummaryDisplayMixin(LegalMatterAISummaryHostContract):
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
        refresh_failure_reason = None
        refresh_failed_at = None
        failure_reason = latest_run.get("failure_reason")
        if status == "failed" and display_summary:
            refresh_failure_reason = failure_reason
            refresh_failed_at = latest_run.get("completed_at") or latest_run.get("updated_at")
            failure_reason = None
            if display_status in {"completed", "stale", "superseded"}:
                run_status = "completed"
        return LegalMatterIntelligenceStatus(
            run_status=run_status,
            latest_summary_id=(display_summary or {}).get("summary_id"),
            active_summary_id=latest_run.get("summary_id"),
            active_run_status=("queued" if status == "pending" and latest_run.get("queued_at") else status)
            if status in {"pending", "completed", "failed"}
            else None,
            failure_reason=failure_reason,
            refresh_failure_reason=refresh_failure_reason,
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
            one_line_takeaway=self._clean_text(sections.get("one_line_takeaway") or sections.get("takeaway")),
            current_position=self._clean_text(sections.get("current_status")),
            client_position=self._clean_text(
                sections.get("client_position")
                or sections.get("position_for_client")
                or sections.get("client_side_position")
            ),
            case_overview=self._clean_text(sections.get("case_overview")),
            key_issues=self._matter_intelligence_items(sections.get("key_issues")),
            risks_to_watch=self._matter_intelligence_items(sections.get("risk_flags")),
            lawyer_attention_points=self._matter_intelligence_items(sections.get("lawyer_attention_points")),
            missing_materials=self._matter_intelligence_items(
                sections.get("missing_materials") or sections.get("missing_documents")
            ),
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
        warnings = [warning for warning in summary.get("warnings") or [] if isinstance(warning, dict)]
        warnings.extend(warning for warning in extra_warnings or [] if isinstance(warning, dict))
        if summary.get("status") == "stale":
            warnings.append(
                {
                    "code": "LEGAL_MATTER_SUMMARY_STALE",
                    "message": (
                        "This summary is from an earlier court snapshot and remains visible while a refreshed "
                        "summary is pending."
                    ),
                }
            )
        return warnings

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

    def _matter_intelligence_authorities(
        self,
        *,
        sections: dict[str, Any],
        research_results: Any,
    ) -> list[LegalMatterIntelligenceItem]:
        explicit = self._matter_intelligence_items(
            sections.get("authorities_to_verify")
            or sections.get("supporting_authorities")
            or sections.get("authority_refs")
        )
        if explicit:
            return explicit
        research = research_results if isinstance(research_results, dict) else {}
        authority_values = []
        for key in ("key_precedents", "authorities", "authority_refs", "results"):
            value = research.get(key)
            if isinstance(value, list):
                authority_values.extend(value)
        items: list[LegalMatterIntelligenceItem] = []
        seen: set[str] = set()
        for value in authority_values:
            item = self._matter_intelligence_authority(value)
            if not item:
                continue
            key = "|".join([item.label or "", item.text, item.detail or ""])
            if key in seen:
                continue
            seen.add(key)
            items.append(item)
        return sorted(items, key=lambda item: self._rank_sort_key(item.display_rank))[:5]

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
            changed_sections = [
                str(item)
                for item in brief_change_summary.get("changed_sections") or []
                if str(item).strip()
            ]
            preserved_sections = [
                str(item)
                for item in brief_change_summary.get("preserved_sections") or []
                if str(item).strip()
            ]
            return LegalMatterIntelligenceChangeSummary(
                update_scope=self._clean_text(brief_change_summary.get("update_scope")),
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

    def _matter_intelligence_authority_cards(
        self,
        *,
        sections: dict[str, Any],
        research_results: Any,
    ) -> list[LegalMatterIntelligenceAuthority]:
        raw_values = self._authority_candidate_values(
            sections=sections,
            research_results=research_results,
        )
        cards: list[LegalMatterIntelligenceAuthority] = []
        seen: set[str] = set()
        for value in raw_values:
            card = self._matter_intelligence_authority_card(value)
            if not card:
                continue
            key = "|".join(
                [
                    card.title.lower(),
                    (card.citation or "").lower(),
                    (card.court or "").lower(),
                ]
            )
            if key in seen:
                continue
            seen.add(key)
            cards.append(card)
        return sorted(cards, key=lambda card: self._rank_sort_key(card.display_rank))[:5]

    def _authority_candidate_values(self, *, sections: dict[str, Any], research_results: Any) -> list[Any]:
        explicit_values: list[Any] = []
        for key in (
            "authority_cards",
            "precedent_analysis",
            "authorities_to_verify",
            "supporting_authorities",
            "authority_refs",
        ):
            value = sections.get(key)
            if isinstance(value, list):
                explicit_values.extend(value)
            elif value not in (None, "", [], {}):
                explicit_values.append(value)
        if explicit_values:
            return explicit_values

        research = research_results if isinstance(research_results, dict) else {}
        research_values: list[Any] = []
        for key in ("key_precedents", "authorities", "authority_refs", "results"):
            value = research.get(key)
            if isinstance(value, list):
                research_values.extend(value)
            elif value not in (None, "", [], {}):
                research_values.append(value)
        return research_values

    def _matter_intelligence_authority_card(self, value: Any) -> LegalMatterIntelligenceAuthority | None:
        if isinstance(value, dict):
            source_text = value.get("source") if isinstance(value.get("source"), str) else None
            source_refs = self._source_ref_values(value.get("source_refs"))
            title = self._clean_text(
                value.get("title")
                or value.get("case_name")
                or value.get("name")
                or value.get("citation")
                or value.get("label")
                or value.get("text")
                or value.get("document_id")
            )
            if not title:
                return None
            return LegalMatterIntelligenceAuthority(
                title=title,
                citation=self._clean_text(value.get("citation")),
                court=self._clean_text(value.get("court")),
                ratio=self._clean_text(
                    value.get("ratio")
                    or value.get("holding")
                    or value.get("summary")
                    or value.get("snippet")
                    or value.get("detail")
                    or value.get("text")
                ),
                applies_to_matter=self._clean_text(
                    value.get("applies_to_matter")
                    or value.get("application")
                    or value.get("relevance")
                    or value.get("why_relevant")
                    or value.get("why_it_matters")
                ),
                provider=self._clean_text(value.get("provider") or value.get("source_provider") or source_text),
                source_label=self._clean_text(
                    value.get("source_label")
                    or value.get("source_title")
                    or source_text
                    or self._source_ref_label(source_refs)
                ),
                source_url=self._safe_source_url(
                    value.get("source_url") or value.get("url") or self._source_ref_url(source_refs)
                ),
                display_rank=self._display_rank(value.get("display_rank")),
            )
        title = self._clean_text(value)
        return LegalMatterIntelligenceAuthority(title=title) if title else None

    def _matter_intelligence_authority(self, value: Any) -> LegalMatterIntelligenceItem | None:
        if isinstance(value, dict):
            source_refs = self._source_ref_values(value.get("source_refs") or value.get("document_id"))
            label = self._clean_text(
                value.get("title")
                or value.get("case_name")
                or value.get("name")
                or value.get("citation")
                or value.get("document_id")
            )
            detail_parts = [
                self._clean_text(value.get("citation")),
                self._clean_text(value.get("court")),
                self._clean_text(value.get("year")),
            ]
            detail = " · ".join(part for part in detail_parts if part and part != label)
            text = label or self._clean_text(value.get("summary") or value.get("snippet") or value.get("text"))
            if not text:
                return None
            return LegalMatterIntelligenceItem(
                text=text,
                label=label,
                detail=detail or self._clean_text(value.get("summary") or value.get("snippet")),
                source_refs=source_refs,
                source_label=self._clean_text(
                    value.get("source_label") or value.get("source_title") or self._source_ref_label(source_refs)
                ),
                source_url=self._safe_source_url(
                    value.get("source_url") or value.get("url") or self._source_ref_url(source_refs)
                ),
                provider=self._clean_text(value.get("provider") or value.get("source_provider")),
                display_rank=self._display_rank(value.get("display_rank")),
                why_it_matters=self._clean_text(
                    value.get("applies_to_matter") or value.get("relevance") or value.get("why_it_matters")
                ),
            )
        text = self._clean_text(value)
        return LegalMatterIntelligenceItem(text=text) if text else None

    def _checked_material_summary(self, sources: list[LegalMatterIntelligenceSource]) -> list[str]:
        if not sources:
            return []
        labels = {
            "court_snapshot": "court record",
            "court_order": "court order",
            "uploaded_document": "uploaded file",
            "document": "document",
            "lawyer_note": "lawyer note",
            "note": "note",
        }
        counts: dict[str, int] = {}
        for source in sources:
            source_type = (source.type or "source").strip().lower()
            label = labels.get(source_type, source_type.replace("_", " "))
            counts[label] = counts.get(label, 0) + 1
        return [
            f"{count} {label}{'' if count == 1 else 's'}"
            for label, count in sorted(counts.items(), key=lambda item: item[0])
        ]

    def _matter_intelligence_sources(
        self,
        sections: dict[str, Any],
        source_manifest: Any,
    ) -> list[LegalMatterIntelligenceSource]:
        raw_refs = list(self._source_ref_values(sections.get("source_refs")))
        if isinstance(source_manifest, dict):
            court_snapshot = source_manifest.get("court_snapshot")
            if isinstance(court_snapshot, dict):
                raw_refs.append(
                    {**court_snapshot, "source_type": court_snapshot.get("source_type") or "court_snapshot"}
                )
            raw_refs.extend(
                {**item, "source_type": item.get("source_type") or "uploaded_document"}
                for item in source_manifest.get("documents") or []
                if isinstance(item, dict)
            )
            raw_refs.extend(
                {**item, "source_type": item.get("source_type") or "lawyer_note"}
                for item in source_manifest.get("notes") or []
                if isinstance(item, dict)
            )
            raw_refs.extend(
                {**item, "source_type": item.get("source_type") or "hearing_outcome"}
                for item in source_manifest.get("hearing_outcomes") or []
                if isinstance(item, dict)
            )

        sources: list[LegalMatterIntelligenceSource] = []
        seen: set[str] = set()
        for ref in raw_refs:
            source = self._matter_intelligence_source(ref)
            if not source:
                continue
            key = "|".join(
                [
                    source.type or "",
                    source.source_id or "",
                    source.locator or "",
                    source.label,
                ]
            )
            if key in seen:
                continue
            seen.add(key)
            sources.append(source)
        return sources[:20]

    def _matter_intelligence_source(self, value: Any) -> LegalMatterIntelligenceSource | None:
        if isinstance(value, dict):
            label = self._clean_text(
                value.get("label") or value.get("title") or value.get("source_id") or value.get("url")
            )
            if not label:
                return None
            return LegalMatterIntelligenceSource(
                label=label,
                type=self._clean_text(value.get("type") or value.get("source_type")),
                source_id=self._clean_text(value.get("source_id") or value.get("document_id") or value.get("note_id")),
                locator=self._clean_text(value.get("locator")),
                url=self._safe_source_url(value.get("url")),
            )
        label = self._clean_text(value)
        return LegalMatterIntelligenceSource(label=label) if label else None

    def _source_ref_values(self, value: Any) -> list[dict[str, Any] | str]:
        if not isinstance(value, list):
            value = [value] if value not in (None, "", [], {}) else []
        return [item for item in value if isinstance(item, dict) or self._clean_text(item)]

    def _source_ref_label(self, refs: list[dict[str, Any] | str]) -> str | None:
        first = refs[0] if refs else None
        if isinstance(first, dict):
            return self._clean_text(
                first.get("label") or first.get("title") or first.get("source_id") or first.get("locator")
            )
        return self._clean_text(first)

    def _source_ref_url(self, refs: list[dict[str, Any] | str]) -> str | None:
        first = refs[0] if refs else None
        if isinstance(first, dict):
            return self._safe_source_url(first.get("url") or first.get("source_url"))
        return None

    def _display_rank(self, value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None

    def _parse_datetime(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str) or not value.strip():
            return None
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = f"{normalized[:-1]}+00:00"
        try:
            return datetime.fromisoformat(normalized)
        except ValueError:
            return None

    def _rank_sort_key(self, value: int | None) -> int:
        return value if value is not None else 9999

    def _safe_source_url(self, value: Any) -> str | None:
        url = self._clean_text(value)
        if not url:
            return None
        if url.startswith("/") and not url.startswith("//"):
            return url
        parsed = urlparse(url)
        if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
            return url
        return None

    def _clean_text(self, value: Any) -> str | None:
        text = " ".join(str(value or "").strip().split())
        return text or None
