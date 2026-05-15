"""Vertical attention feed aggregation.

This module keeps the generic dashboard route out of vertical internals while
letting vertical packages contribute already-normalized attention records.
"""

from typing import Any


def collect_vertical_attention(
    domain: str | None, business_id: str, *, limit: int
) -> list[dict[str, Any]]:
    """Return normalized attention records for the current business domain."""
    # Explicit one-vertical registry for now. Promote this to registrar-based
    # discovery before adding the second production vertical collector.
    collectors = {
        "legal": _collect_legal_attention,
    }
    collector = collectors.get((domain or "").strip().lower())
    if not collector:
        return []
    return collector(business_id, limit=limit)


def _collect_legal_attention(business_id: str, *, limit: int) -> list[dict[str, Any]]:
    from services.verticals.legal.container import get_legal_container

    return get_legal_container().service.list_dashboard_attention(
        business_id, limit=limit
    )
