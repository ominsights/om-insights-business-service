"""Vertical attention feed aggregation.

This module keeps the generic dashboard route out of vertical internals while
letting vertical packages contribute already-normalized attention records.
"""

from typing import Any

from services.verticals.dispatch.registry import attention_collectors


def collect_vertical_attention(domain: str | None, business_id: str, *, limit: int) -> list[dict[str, Any]]:
    """Return normalized attention records for the current business domain."""
    collectors = attention_collectors()
    collector = collectors.get((domain or "").strip().lower())
    if not collector:
        return []
    return collector.collect_attention(business_id, limit=limit)
