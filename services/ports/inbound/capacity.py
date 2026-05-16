"""Inbound capacity ports exposed by resource-owning domains."""

from __future__ import annotations

from typing import Protocol


class CapacityResourceHandlerPort(Protocol):
    """Domain-owned plan-capacity hook for one entitlement resource."""

    resource: str

    def enforce_limit(self, business_id: str, limit: int) -> int:
        """Disable or lock resources over `limit`; return affected count."""

    def restore_limit(self, business_id: str, limit: int) -> int:
        """Restore plan-disabled resources that now fit; return affected count."""
