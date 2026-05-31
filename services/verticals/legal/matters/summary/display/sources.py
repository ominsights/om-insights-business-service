"""Display projection for checked Legal intelligence sources."""

from __future__ import annotations

from typing import Any

from models.verticals.legal import LegalMatterIntelligenceSource
from services.verticals.legal.matters.source_context.fingerprint import is_system_generated_import_note_source
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligenceSourcesDisplayMixin(LegalMatterAISummaryHostContract):
    """Build source chips and checked-material summaries for the browser."""

    def _checked_material_summary(self, sources: list[LegalMatterIntelligenceSource]) -> list[str]:
        if not sources:
            return []
        labels = {
            "court_snapshot": "court record",
            "court_order": "court order",
            "uploaded_document": "uploaded file",
            "document": "document",
            "hearing_outcome": "hearing outcome",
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
                if isinstance(item, dict) and not is_system_generated_import_note_source(item)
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
            source_type = self._clean_text(value.get("type") or value.get("source_type"))
            label = self._clean_text(
                value.get("label")
                or value.get("title")
                or self._display_source_type_label(source_type)
                or value.get("url")
            )
            if not label:
                return None
            return LegalMatterIntelligenceSource(
                label=label,
                type=source_type,
                source_id=self._clean_text(value.get("source_id") or value.get("document_id") or value.get("note_id")),
                locator=self._clean_text(value.get("locator")),
                url=self._safe_source_url(value.get("url")),
            )
        label = self._clean_text(value)
        return LegalMatterIntelligenceSource(label=label) if label else None

    @staticmethod
    def _display_source_type_label(source_type: str | None) -> str | None:
        labels = {
            "court_snapshot": "Court record",
            "uploaded_document": "Checked document",
            "lawyer_note": "Lawyer note",
            "hearing_outcome": "Hearing outcome",
        }
        return labels.get(str(source_type or "").strip().lower()) or None
