"""Ports owned by Billing Entitlements.

Billing Entitlements owns billing, entitlement, usage, rate limiting, and resource
capacity decisions. Resource-owning domains implement the capacity hook here so
Billing Entitlements can enforce plan changes without importing their internals.
"""

from __future__ import annotations

from typing import Any, Protocol


class ResourceCounterPort(Protocol):
    """Idempotent resource-counter capability owned by Billing Entitlements."""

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


class EntitlementDecisionPort(Protocol):
    """Billing Entitlements entitlement decision capability."""

    def can_perform(self, **kwargs: Any) -> Any:
        """Return an entitlement decision for one action."""

    def resolve_effective_plan(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        """Return the effective plan tuple used by Billing Entitlements."""


class QueryRateLimitPort(Protocol):
    """Billing Entitlements query rate-limit capability."""

    def check_and_increment(self, **kwargs: Any) -> Any:
        """Atomically check and increment a rate-limit window."""


class QueryUsageRecorderPort(Protocol):
    """Billing Entitlements usage-recording capability."""

    def record_usage(self, **kwargs: Any) -> Any:
        """Record an entitled query usage event."""


class CapacityResourceHandlerPort(Protocol):
    """Domain-owned plan-capacity hook used by Billing Entitlements."""

    resource: str

    def enforce_limit(self, business_id: str, limit: int) -> int:
        """Disable or lock resources over `limit`; return affected count."""

    def restore_limit(self, business_id: str, limit: int) -> int:
        """Restore plan-disabled resources that now fit; return affected count."""
