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

_UNSAFE_OVERDUE_LISTING_PATTERNS = (
    re.compile(r"\bupcoming\b", re.IGNORECASE),
    re.compile(r"\bnext\s+(?:court\s+)?(?:scheduled|listing|hearing|date)\b", re.IGNORECASE),
    re.compile(r"\bscheduled\s+for\b", re.IGNORECASE),
    re.compile(r"\bprepare\s+for\b", re.IGNORECASE),
    re.compile(r"\bwill\s+(?:be\s+)?(?:heard|listed|come\s+up)\b", re.IGNORECASE),
    re.compile(r"\bto\s+be\s+(?:heard|listed)\b", re.IGNORECASE),
)


class LegalMatterSummaryTemporalGuard:
    """Keep listing dates from being persisted with the wrong time role."""

    GUARDED_SCALAR_SECTIONS = ("case_overview", "current_status")

    def apply(
        self,
        *,
        summary_sections: dict[str, Any],
        matter_facts: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not isinstance(summary_sections, dict):
            return summary_sections, []
        today = self._today()
        next_date = self._parse_date(matter_facts.get("next_date"))
        guarded = dict(summary_sections)
        warnings: list[dict[str, Any]] = []

        if next_date and next_date > today:
            replacement = self._source_backed_overview(matter_facts, next_date=next_date, today=today)
            for field in self.GUARDED_SCALAR_SECTIONS:
                value = guarded.get(field)
                if not isinstance(value, str) or not value.strip():
                    continue
                if not self._looks_like_future_listing_marked_completed(value, next_date=next_date):
                    continue
                guarded[field] = replacement
                warnings.append(
                    self._warning(
                        code="LEGAL_SUMMARY_TEMPORAL_GUARD_APPLIED",
                        field=field,
                        message=(
                            "Summary text that treated a future listing as an already-held hearing was replaced "
                            "with source-backed court dates."
                        ),
                        matter_facts=matter_facts,
                    )
                )

        guarded, overdue_warnings = self._guard_overdue_listing_language(
            value=guarded,
            field_path="",
            matter_facts=matter_facts,
            next_date=next_date if next_date and next_date <= today else None,
            today=today,
        )
        warnings.extend(overdue_warnings)
        return guarded, warnings

    def _guard_overdue_listing_language(
        self,
        *,
        value: Any,
        field_path: str,
        matter_facts: dict[str, Any],
        next_date: date | None,
        today: date,
    ) -> tuple[Any, list[dict[str, Any]]]:
        if isinstance(value, str):
            if next_date and self._looks_like_overdue_listing_marked_upcoming(value, next_date=next_date):
                replacement = (
                    self._source_backed_overview(matter_facts, next_date=next_date, today=today)
                    if field_path in self.GUARDED_SCALAR_SECTIONS
                    else self._source_backed_overdue_listing_instruction(
                        matter_facts,
                        next_date=next_date,
                        today=today,
                    )
                )
                return replacement, [
                    self._warning(
                        code="LEGAL_SUMMARY_OVERDUE_LISTING_GUARD_APPLIED",
                        field=field_path,
                        message=(
                            "Summary text that treated an already-past provider listed date as upcoming was "
                            "replaced with source-backed freshness guidance."
                        ),
                        matter_facts=matter_facts,
                    )
                ]

            past_source_listing = self._past_source_listing_marked_upcoming(value, today=today)
            if past_source_listing:
                return self._source_backed_historical_listing_instruction(
                    listed_date=past_source_listing,
                    today=today,
                ), [
                    self._warning(
                        code="LEGAL_SUMMARY_PAST_SOURCE_LISTING_GUARD_APPLIED",
                        field=field_path,
                        message=(
                            "Summary text that treated a past source-listed date as upcoming was replaced "
                            "with historical listing guidance."
                        ),
                        matter_facts=matter_facts,
                    )
                ]
            return value, []
        if isinstance(value, list):
            guarded_items: list[Any] = []
            warnings: list[dict[str, Any]] = []
            for index, item in enumerate(value):
                guarded_item, item_warnings = self._guard_overdue_listing_language(
                    value=item,
                    field_path=f"{field_path}[{index}]" if field_path else f"[{index}]",
                    matter_facts=matter_facts,
                    next_date=next_date,
                    today=today,
                )
                guarded_items.append(guarded_item)
                warnings.extend(item_warnings)
            return guarded_items, warnings
        if isinstance(value, dict):
            guarded_item = self._guard_temporal_summary_item(
                value=value,
                field_path=field_path,
                matter_facts=matter_facts,
                today=today,
            )
            if guarded_item:
                return guarded_item
            guarded_dict: dict[str, Any] = {}
            warnings: list[dict[str, Any]] = []
            for key, item in value.items():
                child_path = f"{field_path}.{key}" if field_path else str(key)
                guarded_item, item_warnings = self._guard_overdue_listing_language(
                    value=item,
                    field_path=child_path,
                    matter_facts=matter_facts,
                    next_date=next_date,
                    today=today,
                )
                guarded_dict[key] = guarded_item
                warnings.extend(item_warnings)
            return guarded_dict, warnings
        return value, []

    def _looks_like_future_listing_marked_completed(self, text: str, *, next_date: date) -> bool:
        normalized = " ".join(text.split())
        lower = normalized.lower()
        if not any(marker in lower for marker in self._date_markers(next_date)):
            return False
        return any(pattern.search(normalized) for pattern in _UNSAFE_COMPLETED_HEARING_PATTERNS)

    def _looks_like_overdue_listing_marked_upcoming(self, text: str, *, next_date: date) -> bool:
        normalized = " ".join(text.split())
        lower = normalized.lower()
        if not any(marker in lower for marker in self._date_markers(next_date)):
            return False
        if any(marker in lower for marker in ("already past", "overdue", "provider still reports")):
            return False
        return any(pattern.search(normalized) for pattern in _UNSAFE_OVERDUE_LISTING_PATTERNS)

    def _past_source_listing_marked_upcoming(self, text: str, *, today: date) -> date | None:
        normalized = " ".join(text.split())
        lower = normalized.lower()
        past_listing_markers = (
            "already past",
            "historical listed date",
            "provider-reported listed date",
        )
        if any(marker in lower for marker in past_listing_markers):
            return None
        if not any(pattern.search(normalized) for pattern in _UNSAFE_OVERDUE_LISTING_PATTERNS):
            return None
        mentioned_dates = self._mentioned_dates(normalized)
        if any(item >= today for item in mentioned_dates):
            return None
        candidates = [item for item in mentioned_dates if item < today]
        if not candidates:
            return None
        return max(candidates)

    def _guard_temporal_summary_item(
        self,
        *,
        value: dict[str, Any],
        field_path: str,
        matter_facts: dict[str, Any],
        today: date,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
        item_fields = {
            key: self._text(value.get(key))
            for key in ("label", "text", "detail", "change_reason", "display_reason", "why_it_matters")
            if value.get(key)
        }
        if not item_fields:
            return None
        combined = " ".join(item_fields.values())
        listed_date = self._past_source_listing_marked_upcoming(combined, today=today)
        if not listed_date:
            return None
        instruction = self._source_backed_historical_listing_instruction(
            listed_date=listed_date,
            today=today,
        )
        guarded = dict(value)
        guarded["label"] = "Past listing found in older source"
        guarded["text"] = instruction
        if "detail" in guarded:
            guarded["detail"] = instruction
        for noisy_reason in ("change_reason", "display_reason", "why_it_matters"):
            if noisy_reason in guarded:
                guarded[noisy_reason] = ""
        return guarded, [
            self._warning(
                code="LEGAL_SUMMARY_PAST_SOURCE_LISTING_GUARD_APPLIED",
                field=field_path,
                message=(
                    "Summary item that treated a past source-listed date as upcoming was replaced with "
                    "historical listing guidance."
                ),
                matter_facts=matter_facts,
            )
        ]

    def _source_backed_overview(self, matter_facts: dict[str, Any], *, next_date: date, today: date) -> str:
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
        if next_date > today:
            date_parts.append(
                f"Next listing: {next_date.isoformat()}{f' for {purpose}' if purpose else ''}."
            )
        else:
            date_parts.append(
                self._source_backed_overdue_listing_instruction(
                    matter_facts,
                    next_date=next_date,
                    today=today,
                )
            )
        return " ".join([sentence, *date_parts]).strip()

    def _source_backed_overdue_listing_instruction(
        self,
        matter_facts: dict[str, Any],
        *,
        next_date: date,
        today: date,
    ) -> str:
        purpose = self._text(matter_facts.get("current_purpose") or matter_facts.get("court_stage"))
        return (
            f"Provider-reported listed date: {next_date.isoformat()}"
            f"{f' for {purpose}' if purpose else ''}. "
            f"That date is already past as of {today.isoformat()}; verify the latest cause list or registry "
            "update before preparation."
        )

    def _source_backed_historical_listing_instruction(self, *, listed_date: date, today: date) -> str:
        return (
            f"Checked court material mentions listed date {listed_date.isoformat()}. "
            f"That date is already past as of {today.isoformat()}; do not treat it as the current listing. "
            "Verify the latest cause list or registry update before preparation."
        )

    def _warning(
        self,
        *,
        code: str,
        field: str,
        message: str,
        matter_facts: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "code": code,
            "field": field,
            "message": message,
            "source_refs": [
                ref
                for ref in ("matter:next_date", "matter:last_hearing_date", "matter:current_purpose")
                if matter_facts.get(ref.split(":", 1)[1])
            ],
        }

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
            f"{month_full} {day}, {value.year}",
            f"{month_short} {day}, {value.year}",
            f"{month_full} {day} {value.year}",
            f"{month_short} {day} {value.year}",
        }

    def _mentioned_dates(self, text: str) -> list[date]:
        dates: list[date] = []
        for match in re.finditer(r"\b((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", text):
            self._append_date(dates, int(match.group(1)), int(match.group(2)), int(match.group(3)))
        for match in re.finditer(r"\b(\d{1,2})[-/.](\d{1,2})[-/.]((?:19|20)\d{2})\b", text):
            self._append_date(dates, int(match.group(3)), int(match.group(2)), int(match.group(1)))
        for match in re.finditer(
            r"\b([A-Za-z]{3,9})\s+(\d{1,2}),?\s+((?:19|20)\d{2})\b"
            r"|\b(\d{1,2})\s+([A-Za-z]{3,9}),?\s+((?:19|20)\d{2})\b",
            text,
        ):
            parsed = self._parse_spoken_date(match.group(0))
            if parsed:
                dates.append(parsed)
        return sorted(set(dates))

    def _append_date(self, dates: list[date], year: int, month: int, day: int) -> None:
        try:
            dates.append(date(year, month, day))
        except ValueError:
            return

    def _parse_spoken_date(self, value: str) -> date | None:
        raw = " ".join(value.replace(",", " ").split())
        for pattern in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(raw, pattern).date()
            except ValueError:
                continue
        return None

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
