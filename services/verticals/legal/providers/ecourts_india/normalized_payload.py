"""Lean normalized snapshot assembly for eCourts Case Detail.

`normalized_payload` is what confirm/sync can replay as structured import truth.
It intentionally excludes broad evidence, quality, source index, provider
transport, and raw payload. Those stay as top-level snapshot/audit material so a
future caller cannot mistake diagnostics for fields that should become a matter.
Compact IA/application records are intentionally preserved because they are
source-backed case context that downstream Legal intelligence already consumes.
"""

from __future__ import annotations

from typing import Any


class EcourtsIndiaNormalizedPayloadMixin:
    """Build replay-safe normalized payloads from curated court source material."""

    def _lean_normalized_payload(
        self,
        *,
        court_record_facts: Any,
        timeline: list[Any],
        orders: list[Any],
        obligation_candidates: list[Any] | None = None,
        change_signals: list[Any] | None = None,
        applications: list[Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "court_record_facts": court_record_facts.model_dump(mode="json"),
            "timeline_events": [event.model_dump(mode="json") for event in timeline],
            "orders": [order.model_dump(mode="json") for order in orders],
            "applications": self._compact_normalized_applications(applications or []),
            "obligation_candidates": [
                item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                for item in (obligation_candidates or [])
            ],
            "change_signals": [
                item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                for item in (change_signals or [])
            ],
        }

    def _compact_normalized_applications(self, applications: list[Any]) -> list[dict[str, Any]]:
        """Keep source-backed IA context without raw provider debug fields."""

        allowed_fields = (
            "ia_number",
            "particular",
            "classification",
            "filed_by",
            "filing_date",
            "filing_number",
            "registration_date",
            "status",
            "respondent",
            "action_type",
            "bench_location",
            "remark",
            "source_ref",
            "trust_state",
        )
        compact: list[dict[str, Any]] = []
        for item in applications:
            record = item.model_dump(mode="json") if hasattr(item, "model_dump") else item
            if not isinstance(record, dict):
                continue
            compact_record = {
                field: record.get(field)
                for field in allowed_fields
                if record.get(field) not in (None, "", [], {})
            }
            if compact_record:
                compact.append(compact_record)
        return compact
