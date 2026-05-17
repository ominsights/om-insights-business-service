"""Billing Entitlements capacity enforcement.

Billing Entitlements owns the decision that a plan downgrade must enforce resource
limits. Owning domains own the actual mutation of their records. This service
bridges those two ideas with small resource handlers so the repository layer
does not query Legal, KB, Documents, or MCP collections directly.
"""

from __future__ import annotations

from services.billing_entitlements.ports import CapacityResourceHandlerPort


class CapacityEnforcementService:
    """Routes capacity actions to domain-owned handlers by resource name."""

    def __init__(self, handlers: list[CapacityResourceHandlerPort] | None = None):
        self._handlers = {handler.resource: handler for handler in handlers or []}

    def enforce_limits(self, business_id: str, limits: dict[str, int]) -> dict[str, int]:
        """Apply downgrade limits for every registered resource handler."""

        results: dict[str, int] = {}
        for resource, handler in self._handlers.items():
            limit = int(limits.get(resource, -1))
            results[resource] = 0 if limit == -1 else handler.enforce_limit(business_id, limit)
        return results

    def restore_limits(self, business_id: str, limits: dict[str, int]) -> dict[str, int]:
        """Restore resources previously disabled by plan enforcement."""

        results: dict[str, int] = {}
        for resource, handler in self._handlers.items():
            limit = int(limits.get(resource, -1))
            results[resource] = handler.restore_limit(business_id, limit)
        return results
