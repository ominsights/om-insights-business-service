"""Temporal truth policy for Legal matter summaries."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any

_UNSAFE_COMPLETED_HEARING_PATTERNS = (
    re.compile(r"\b(?:latest|last)\s+(?:recorded\s+)?hearing\s+(?:was\s+)?held\b", re.IGNORECASE),
    re.compile(r"\bhearing\s+(?:was\s+)?held\s+on\b", re.IGNORECASE),
    re.compile(r"\bwas\s+heard\s+on\b", re.IGNORECASE),
)


class LegalMatterSummaryTemporalGuard:
    """Keep future listing dates from being persisted as completed-hearing prose."""

    GUARDED_SCALAR_SECTIONS = ("case_overview", "current_status")

    def apply(
        self,
        *,
        summary_sections: dict[str, Any],
        matter_facts: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not isinstance(summary_sections, dict):
            return summary_sections, []
        next_date = self._parse_date(matter_facts.get("next_date"))
        if not next_date or next_date <= self._today():
            return dict(summary_sections), []

        guarded = dict(summary_sections)
        warnings: list[dict[str, Any]] = []
        replacement = self._source_backed_overview(matter_facts, next_date=next_date)
        for field in self.GUARDED_SCALAR_SECTIONS:
            value = guarded.get(field)
            if not isinstance(value, str) or not value.strip():
                continue
            if not self._looks_like_future_listing_marked_completed(value, next_date=next_date):
                continue
            guarded[field] = replacement
            warnings.append(
                {
                    "code": "LEGAL_SUMMARY_TEMPORAL_GUARD_APPLIED",
                    "field": field,
                    "message": (
                        "Summary text that treated a future listing as an already-held hearing was replaced "
                        "with source-backed court dates."
                    ),
                    "source_refs": [
                        ref
                        for ref in ("matter:next_date", "matter:last_hearing_date", "matter:current_purpose")
                        if matter_facts.get(ref.split(":", 1)[1])
                    ],
                }
            )
        return guarded, warnings

    def _looks_like_future_listing_marked_completed(self, text: str, *, next_date: date) -> bool:
        normalized = " ".join(text.split())
        lower = normalized.lower()
        if not any(marker in lower for marker in self._date_markers(next_date)):
            return False
        return any(pattern.search(normalized) for pattern in _UNSAFE_COMPLETED_HEARING_PATTERNS)

    def _source_backed_overview(self, matter_facts: dict[str, Any], *, next_date: date) -> str:
        title = self._text(matter_facts.get("title")) or "This matter"
        court = self._text(matter_facts.get("court_name"))
        status = self._text(matter_facts.get("status") or matter_facts.get("court_status"))
        purpose = self._text(matter_facts.get("current_purpose") or matter_facts.get("court_stage"))
        last_hearing = self._parse_date(matter_facts.get("last_hearing_date"))
        parts: list[str] = [title]
        if court:
            parts.append(f"is before {court}")
        if status:
            parts.append(f"with court status {status}")
        sentence = " ".join(parts).strip()
        if not sentence.endswith("."):
            sentence += "."
        date_parts = []
        if last_hearing:
            date_parts.append(f"Last completed hearing: {last_hearing.isoformat()}.")
        date_parts.append(
            f"Next listing: {next_date.isoformat()}{f' for {purpose}' if purpose else ''}."
        )
        return " ".join([sentence, *date_parts]).strip()

    def _date_markers(self, value: date) -> set[str]:
        month_full = value.strftime("%B").lower()
        month_short = value.strftime("%b").lower()
        day = str(value.day)
        return {
            value.isoformat().lower(),
            value.strftime("%d-%m-%Y").lower(),
            value.strftime("%d/%m/%Y").lower(),
            f"{day} {month_full} {value.year}",
            f"{day} {month_short} {value.year}",
        }

    def _parse_date(self, value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if not isinstance(value, str):
            return None
        raw = value.strip()
        if not raw:
            return None
        try:
            if "T" in raw:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None

    def _today(self) -> date:
        return datetime.now(timezone.utc).date()

    def _text(self, value: Any) -> str:
        return " ".join(str(value or "").strip().split())[:500]


_TEMPORAL_GUARD = LegalMatterSummaryTemporalGuard()


def apply_matter_summary_temporal_guard(
    *,
    summary_sections: dict[str, Any],
    matter_facts: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Apply the shared temporal truth guard without recreating policy state."""
    return _TEMPORAL_GUARD.apply(summary_sections=summary_sections, matter_facts=matter_facts)
