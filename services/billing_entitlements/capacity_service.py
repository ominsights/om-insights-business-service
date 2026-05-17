"""Billing Entitlements capacity enforcement.

Billing Entitlements owns the decision that a plan downgrade must enforce resource
limits. Owning domains own the actual mutation of their records. This service
bridges those two ideas with small resource handlers so the repository layer
does not query Legal, KB, Documents, or MCP collections directly.
"""

from __future__ import annotations

from time import perf_counter

from shared_layer.logging import StructuredLogger

from services.billing_entitlements.ports import CapacityResourceHandlerPort
from services.common.observability import duration_ms

logger = StructuredLogger.get_logger("business-service.billing")


class CapacityEnforcementService:
    """Routes capacity actions to domain-owned handlers by resource name."""

    def __init__(self, handlers: list[CapacityResourceHandlerPort] | None = None):
        self._handlers = {handler.resource: handler for handler in handlers or []}

    def enforce_limits(self, business_id: str, limits: dict[str, int]) -> dict[str, int]:
        """Apply downgrade limits for every registered resource handler."""

        results: dict[str, int] = {}
        for resource, handler in self._handlers.items():
            limit = int(limits.get(resource, -1))
            results[resource] = self._run_handler(
                operation="enforce_capacity_limit",
                handler=handler,
                business_id=business_id,
                limit=limit,
                skip_unbounded=True,
            )
        return results

    def restore_limits(self, business_id: str, limits: dict[str, int]) -> dict[str, int]:
        """Restore resources previously disabled by plan enforcement."""

        results: dict[str, int] = {}
        for resource, handler in self._handlers.items():
            limit = int(limits.get(resource, -1))
            results[resource] = self._run_handler(
                operation="restore_capacity_limit",
                handler=handler,
                business_id=business_id,
                limit=limit,
                skip_unbounded=False,
            )
        return results

    def _run_handler(
        self,
        *,
        operation: str,
        handler: CapacityResourceHandlerPort,
        business_id: str,
        limit: int,
        skip_unbounded: bool,
    ) -> int:
        started_at = perf_counter()
        if skip_unbounded and limit == -1:
            logger.info(
                "Capacity enforcement skipped for unbounded resource",
                component="CapacityEnforcementService",
                operation=operation,
                business_id=business_id,
                resource=handler.resource,
                limit=limit,
                changed_count=0,
                duration_ms=duration_ms(started_at),
            )
            return 0
        try:
            changed_count = (
                handler.enforce_limit(business_id, limit)
                if operation == "enforce_capacity_limit"
                else handler.restore_limit(business_id, limit)
            )
        except Exception as exc:
            logger.warning(
                "Capacity handler failed",
                component="CapacityEnforcementService",
                operation=operation,
                business_id=business_id,
                resource=handler.resource,
                limit=limit,
                duration_ms=duration_ms(started_at),
                error_type=exc.__class__.__name__,
            )
            raise
        logger.info(
            "Capacity handler completed",
            component="CapacityEnforcementService",
            operation=operation,
            business_id=business_id,
            resource=handler.resource,
            limit=limit,
            changed_count=int(changed_count or 0),
            duration_ms=duration_ms(started_at),
        )
        return int(changed_count or 0)
