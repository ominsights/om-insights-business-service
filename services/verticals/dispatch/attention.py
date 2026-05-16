"""Vertical attention feed aggregation.

This module keeps the generic dashboard route out of vertical internals while
letting vertical packages contribute already-normalized attention records.
"""

from typing import Any

from services.ports.inbound.verticals import VerticalAttentionCollectorPort


def collect_vertical_attention(
    domain: str | None, business_id: str, *, limit: int
) -> list[dict[str, Any]]:
    """Return normalized attention records for the current business domain."""
    # Explicit one-vertical registry for now. Promote this to registrar-based
    # discovery before adding the second production vertical collector.
    collectors = _attention_collectors()
    collector = collectors.get((domain or "").strip().lower())
    if not collector:
        return []
    return collector.collect_attention(business_id, limit=limit)


def _attention_collectors() -> dict[str, VerticalAttentionCollectorPort]:
    from services.verticals.legal.ports import LegalAttentionCollector

    collector = LegalAttentionCollector()
    return {collector.domain: collector}
