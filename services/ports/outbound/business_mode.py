"""Outbound Business Mode ports used by resource-owning services."""

from __future__ import annotations

from typing import Any, Protocol


class ResourceCounterPort(Protocol):
    """Idempotent resource-counter capability owned by Business Mode."""

    def record_delta(
        self,
        *,
        business_id: str,
        resource: str,
        delta: int,
        source: str,
        idempotency_key: str,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        """Record a resource-count delta and return the updated count."""

    def repair_count(
        self,
        *,
        business_id: str,
        resource: str,
        count: int,
        source: str,
    ) -> int:
        """Repair a resource counter from a domain-owned authoritative count."""
