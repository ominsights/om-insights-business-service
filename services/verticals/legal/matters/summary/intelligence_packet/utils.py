"""Shared compaction utilities for Legal intelligence packets.

These helpers deliberately trim and normalize only the CE packet representation.
They do not decide court-truth, source-ledger materiality, or UI facts.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligencePacketUtilsMixin(LegalMatterAISummaryHostContract):
    """Small helpers shared by packet evidence, capping, and context builders."""

    def _compact_items(
        self,
        values: Any,
        *,
        limit: int,
        fields: tuple[str, ...],
    ) -> list[dict[str, Any]]:
        """Return a bounded list of compact dictionaries for one evidence group."""
        if not isinstance(values, list):
            return []
        return [
            self._compact_dict(
                {field: item.get(field) for field in fields if isinstance(item, dict)},
                max_value_chars=500,
            )
            for item in values[: max(int(limit), 0)]
            if isinstance(item, dict)
        ]

    def _compact_dict(self, value: dict[str, Any], *, max_value_chars: int) -> dict[str, Any]:
        """Drop empty values and cap string/list values for CE-safe metadata."""
        compact: dict[str, Any] = {}
        for key, item in value.items():
            if item in (None, "", [], {}):
                continue
            if isinstance(item, str):
                compact[key] = self._truncate_text(item, max_value_chars)
            elif isinstance(item, list):
                compact[key] = [
                    self._truncate_text(entry, 180) if isinstance(entry, str) else self._compact_value(entry, 180)
                    for entry in item[:10]
                    if entry not in (None, "", [], {})
                ]
            elif isinstance(item, dict):
                compact_value = self._compact_value(item, max(80, min(max_value_chars, 260)))
                if compact_value not in (None, "", [], {}):
                    compact[key] = compact_value
            else:
                compact[key] = item
        return compact

    def _list_or_empty(self, value: Any) -> list[Any]:
        """Use only real lists from normalized provider payloads."""
        return value if isinstance(value, list) else []

    def _dict_or_empty(self, value: Any) -> dict[str, Any]:
        """Use only real dictionaries from normalized provider payloads."""
        return value if isinstance(value, dict) else {}

    def _today_utc_date(self) -> date:
        return datetime.now(timezone.utc).date()

    def _timeline_events_with_temporal_context(self, values: Any) -> list[Any]:
        """Label event dates so future listings are not misread as completed hearings."""
        if not isinstance(values, list):
            return []
        today = self._today_utc_date()
        annotated: list[Any] = []
        for item in values:
            if not isinstance(item, dict):
                annotated.append(item)
                continue
            event_date = self._parse_date_value(item.get("event_date"))
            if not event_date:
                annotated.append(dict(item))
                continue
            temporal_position = "completed_or_today" if event_date <= today else "upcoming"
            date_role = "completed_event_date" if event_date <= today else "listed_date_not_yet_heard"
            annotated.append(
                {
                    **item,
                    "temporal_position": temporal_position,
                    "date_role": date_role,
                }
            )
        return annotated

    def _edge_preserving_items(self, values: Any, *, limit: int, head_count: int) -> list[Any]:
        """Preserve initial context and latest procedural state for long histories."""
        if not isinstance(values, list):
            return []
        limit = max(int(limit), 0)
        if len(values) <= limit:
            return values
        head_count = min(max(int(head_count), 0), limit)
        tail_count = max(limit - head_count, 0)
        selected = [*values[:head_count], *values[-tail_count:]] if tail_count else values[:head_count]
        return selected[:limit]

    def _latest_dict(self, values: Any) -> dict[str, Any]:
        """Return a compact copy of the latest item in a provider-ordered list."""
        if not isinstance(values, list):
            return {}
        for item in reversed(values):
            if isinstance(item, dict) and item:
                return self._compact_dict(item, max_value_chars=360)
        return {}

    def _latest_completed_dict(self, values: Any) -> dict[str, Any]:
        """Return the latest event whose event date is not in the future."""
        item = self._dated_timeline_edge(values, future=False)
        return self._compact_dict(item, max_value_chars=360) if item else {}

    def _next_listed_dict(self, values: Any) -> dict[str, Any]:
        """Return the nearest future listing event, if the provider included one."""
        item = self._dated_timeline_edge(values, future=True)
        return self._compact_dict(item, max_value_chars=360) if item else {}

    def _dated_timeline_edge(self, values: Any, *, future: bool) -> dict[str, Any] | None:
        if not isinstance(values, list):
            return None
        today = self._today_utc_date()
        candidates: list[tuple[date, int, dict[str, Any]]] = []
        for index, item in enumerate(values):
            if not isinstance(item, dict):
                continue
            event_date = self._parse_date_value(item.get("event_date"))
            if not event_date:
                continue
            if future and event_date > today:
                candidates.append((event_date, index, item))
            elif not future and event_date <= today:
                candidates.append((event_date, index, item))
        if not candidates:
            return None
        key = min if future else max
        return key(candidates, key=lambda candidate: (candidate[0], candidate[1]))[2]

    def _parse_date_value(self, value: Any) -> date | None:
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

    def _compact_value(self, value: Any, max_value_chars: int) -> Any:
        """Recursively cap nested normalized provider values for CE metadata."""
        if value in (None, "", [], {}):
            return None
        if isinstance(value, str):
            return self._truncate_text(value, max_value_chars)
        if isinstance(value, list):
            compact_items = []
            for item in value[:10]:
                if item in (None, "", [], {}):
                    continue
                compact_item = self._compact_value(item, max(60, max_value_chars))
                if compact_item not in (None, "", [], {}):
                    compact_items.append(compact_item)
            return compact_items
        if isinstance(value, dict):
            compact: dict[str, Any] = {}
            for key, item in list(value.items())[:20]:
                compact_item = self._compact_value(item, max(60, max_value_chars))
                if compact_item not in (None, "", [], {}):
                    compact[str(key)] = compact_item
            return compact
        return value
