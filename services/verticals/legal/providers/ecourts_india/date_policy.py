"""Date trust gates for eCourts Case Detail normalization.

eCourts date fields are the easiest place to damage trust: terminal dates often
look like next hearing dates, and provider caches may retain old listings. This
module decides which dates may enter `court_record_facts`; rejected dates remain
available in raw/evidence layers but are withheld from top-line UI.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from models.verticals.legal import is_disposed_court_status


ACTIVE_LISTING_STATUSES = {
    "PENDING",
    "PART_HEARD",
    "PART HEARD",
    "RESERVED",
}


class EcourtsIndiaDatePolicyMixin:
    """Keep court date promotion strict; raw dates remain available in evidence."""

    def _next_date(self, data: dict[str, Any]) -> str | None:
        selected = self._trusted_next_date_source(data)
        return selected[1] if selected else None

    def _trusted_next_date_source(self, data: dict[str, Any]) -> tuple[str, str] | None:
        source_key, value = self._first_non_generic_value_with_key(
            data,
            ["nextDate", "next_date", "dateNextList", "nextHearingDate"],
        )
        if not source_key or not value:
            return None
        if not self._is_trusted_next_date(data, value):
            return None
        return self._case_data_source_ref(data, source_key), value

    def _is_trusted_next_date(self, data: dict[str, Any], value: str) -> bool:
        # The next-date rule is deliberately fail-closed. If status, terminal
        # date, calendar position, or completed-hearing evidence contradicts the
        # listing, the UI gets no next date instead of a confident stale one.
        parsed = self._parse_provider_date(value)
        if parsed is None:
            return False
        status_text = self._court_status_text(data)
        if self._next_date_blocked_by_status(status_text):
            return False
        if self._next_date_matches_terminal_date(data, value):
            return False
        today = datetime.now(timezone.utc).date()
        if parsed.date() < today:
            return False
        latest_completed = self._latest_completed_hearing_date_for_listing_validation(data)
        if latest_completed and parsed.date() <= latest_completed.date():
            return False
        return True

    def _next_date_blocked_by_status(self, status_text: str | None) -> bool:
        normalized = " ".join(str(status_text or "").strip().upper().replace("-", "_").split())
        if not normalized:
            return True
        if is_disposed_court_status(normalized):
            return True
        return normalized not in ACTIVE_LISTING_STATUSES

    def _next_date_matches_terminal_date(self, data: dict[str, Any], value: str) -> bool:
        parsed = self._parse_provider_date(value)
        terminal = self._terminal_case_date_for_gate(data)
        return bool(parsed and terminal and parsed.date() <= terminal.date())

    def _terminal_case_date_for_gate(self, data: dict[str, Any]) -> datetime | None:
        if not is_disposed_court_status(self._court_status_text(data)):
            return None
        terminal_date = self._parse_provider_date(
            self._string(self._first_present(data, ["decisionDate", "decision_date", "disposalDate"]))
        )
        if terminal_date:
            return terminal_date
        selected_last = self._selected_last_hearing_date_source(data)
        if selected_last:
            parsed_last = self._parse_provider_date(selected_last[1])
            if parsed_last:
                return parsed_last
        return self._latest_order_date_for_terminal_case(data)

    def _last_hearing_date(self, data: dict[str, Any]) -> str | None:
        selected = self._selected_last_hearing_date_source(data)
        return selected[1] if selected else None

    def _selected_last_hearing_date_source(self, data: dict[str, Any]) -> tuple[str, str] | None:
        explicit_key, explicit = self._first_non_generic_value_with_key(
            data,
            ["lastHearingDate", "last_hearing_date"],
        )
        if not explicit_key or not explicit:
            return None
        parsed = self._parse_provider_date(explicit)
        if parsed and parsed.date() > datetime.now(timezone.utc).date():
            return None
        return self._case_data_source_ref(data, explicit_key), explicit

    def _latest_completed_hearing_date_for_listing_validation(self, data: dict[str, Any]) -> datetime | None:
        # Hearing history is negative evidence only: it can reject an unsafe
        # next_date, but it must not fabricate a displayed last/next hearing.
        candidates: list[datetime] = []
        terminal_date = self._terminal_case_date_for_gate(data)
        if terminal_date:
            candidates.append(terminal_date)
        selected_last = self._selected_last_hearing_date_source(data)
        if selected_last:
            parsed = self._parse_provider_date(selected_last[1])
            if parsed:
                candidates.append(parsed)
        latest_history = self._latest_hearing_history_source(data)
        if latest_history:
            parsed = self._parse_provider_date(latest_history[0])
            if parsed:
                candidates.append(parsed)
        return max(candidates) if candidates else None
