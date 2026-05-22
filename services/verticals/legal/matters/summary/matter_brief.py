"""Matter brief shaping for Legal matter AI summaries.

This file owns the compact, CE-facing representation of an imported Legal
matter. It is not persistence and it is not prompt writing. It selects the
matter facts, timeline highlights, orders, obligations, and change signals that
CE needs, then caps the payload so the worker cannot send an unbounded snapshot.
"""

from __future__ import annotations

import json
from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryBriefMixin(LegalMatterAISummaryHostContract):
    """Build a compact CE-facing matter brief from normalized import data."""

    def _build_matter_ai_summary_brief(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Create the compact matter brief embedded in CE request metadata.

        The persisted matter is preferred for business-owned fields, while the
        normalized provider snapshot fills gaps and provides imported artifacts.
        The `source_limits` block keeps truncation observable to CE and logs.
        """
        source_matter = normalized_payload.get("matter") if isinstance(normalized_payload, dict) else {}
        source_matter = source_matter if isinstance(source_matter, dict) else {}
        brief = {
            "matter": self._compact_dict(
                {
                    "matter_id": matter.get("matter_id"),
                    "title": matter.get("title") or source_matter.get("title"),
                    "cnr_number": matter.get("cnr_number") or source_matter.get("cnr_number"),
                    "court_name": matter.get("court_name") or source_matter.get("court_name"),
                    "case_type": matter.get("case_type") or source_matter.get("case_type"),
                    "case_type_full": matter.get("case_type_full") or source_matter.get("case_type_full"),
                    "status": matter.get("status") or source_matter.get("status"),
                    "court_stage": matter.get("court_stage") or source_matter.get("stage"),
                    "current_purpose": matter.get("current_purpose") or source_matter.get("current_purpose"),
                    "client_role": matter.get("client_role"),
                    "client_name": matter.get("client_name"),
                    "opponent_name": matter.get("opponent_name"),
                    "petitioners": matter.get("petitioners") or source_matter.get("petitioners"),
                    "respondents": matter.get("respondents") or source_matter.get("respondents"),
                    "advocates": matter.get("advocates") or source_matter.get("advocates"),
                    "acts_sections": matter.get("acts_sections") or source_matter.get("acts_sections"),
                    "next_date": matter.get("next_date") or source_matter.get("next_date"),
                    "filing_date": matter.get("filing_date") or source_matter.get("filing_date"),
                    "registration_date": matter.get("registration_date") or source_matter.get("registration_date"),
                    "last_business_text": matter.get("last_business_text") or source_matter.get("last_business_text"),
                    "judges": matter.get("judges") or source_matter.get("judges"),
                    "district": matter.get("district") or source_matter.get("district"),
                    "state": matter.get("state") or source_matter.get("state"),
                },
                max_value_chars=700,
            ),
            "timeline_highlights": self._compact_items(
                normalized_payload.get("timeline_events"),
                limit=12,
                fields=("event_date", "event_type", "title", "description", "business_text", "source_ref"),
            ),
            "recent_orders": self._compact_items(
                normalized_payload.get("orders"),
                limit=8,
                fields=("order_date", "title", "filename", "text_excerpt", "source_ref", "pdf_status"),
            ),
            "obligation_candidates": self._compact_items(
                normalized_payload.get("obligation_candidates"),
                limit=8,
                fields=("description", "responsible_party", "due_date", "source_ref", "proof_required"),
            ),
            "change_signals": self._compact_items(
                normalized_payload.get("change_signals"),
                limit=8,
                fields=("change_kind", "title", "description", "severity", "source_refs"),
            ),
            "source_limits": {
                "timeline_events_total": len(normalized_payload.get("timeline_events") or []),
                "orders_total": len(normalized_payload.get("orders") or []),
                "obligation_candidates_total": len(normalized_payload.get("obligation_candidates") or []),
                "change_signals_total": len(normalized_payload.get("change_signals") or []),
            },
        }
        return self._cap_matter_brief(brief)

    def _cap_matter_brief(self, brief: dict[str, Any]) -> dict[str, Any]:
        """Trim lower-priority evidence lists until the brief fits the size cap.

        Core matter identity stays intact. Lists are reduced in reverse priority
        order so the prompt retains identity and the most compact high-value
        context before optional evidence detail.
        """
        max_chars = int(getattr(self.settings, "matter_ai_summary_matter_brief_max_chars", 0) or 0)
        max_chars = max(max_chars, 2000)
        payload = json.dumps(brief, sort_keys=True, separators=(",", ":"), default=str)
        if len(payload) <= max_chars:
            brief["truncated"] = False
            return brief
        trimmed = dict(brief)
        for key in ("change_signals", "obligation_candidates", "recent_orders", "timeline_highlights"):
            items = list(trimmed.get(key) or [])
            while items and len(json.dumps(trimmed, sort_keys=True, separators=(",", ":"), default=str)) > max_chars:
                items.pop()
                trimmed[key] = items
        trimmed["truncated"] = True
        trimmed["truncation_reason"] = "matter_brief_max_chars"
        return trimmed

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
                    self._truncate_text(entry, 180) if isinstance(entry, str) else entry
                    for entry in item[:10]
                    if entry not in (None, "", [], {})
                ]
            else:
                compact[key] = item
        return compact
