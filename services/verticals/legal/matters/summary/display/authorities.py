"""Display projection for researched authorities in Legal intelligence briefs."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import LegalMatterIntelligenceAuthority, LegalMatterIntelligenceItem
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligenceAuthoritiesDisplayMixin(LegalMatterAISummaryHostContract):
    """Shape authority cards and fallback authority items from CE/research output."""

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
