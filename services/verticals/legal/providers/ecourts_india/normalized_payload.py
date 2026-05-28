"""Lean normalized snapshot assembly for eCourts Case Detail."""

from __future__ import annotations

from typing import Any


class EcourtsIndiaNormalizedPayloadMixin:
    """Build normalized payloads that contain only trusted court facts."""

    def _lean_normalized_payload(
        self,
        *,
        court_record_facts: Any,
        timeline: list[Any],
        orders: list[Any],
        obligation_candidates: list[Any] | None = None,
        change_signals: list[Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "court_record_facts": court_record_facts.model_dump(mode="json"),
            "timeline_events": [event.model_dump(mode="json") for event in timeline],
            "orders": [order.model_dump(mode="json") for order in orders],
            "obligation_candidates": [
                item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                for item in (obligation_candidates or [])
            ],
            "change_signals": [
                item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                for item in (change_signals or [])
            ],
        }
