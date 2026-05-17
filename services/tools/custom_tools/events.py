"""Custom-tool side effects owned by the service layer.

These helpers stage outbox facts, update durable resource counts, and invalidate
MCP cache after repository mutations have succeeded. They are not repository
concerns because they describe product workflow consequences.
"""

from __future__ import annotations

from typing import Any

from shared_layer.logging import StructuredLogger

from exceptions import CustomToolLimitExceededException

logger = StructuredLogger.get_logger("business-service")


class CustomToolEventsMixin:
    """Shared custom-tool side effects and capacity checks."""

    def _enforce_limit(self, business_id: str, business_plan: str | None) -> None:
        count = self._repo.count_by_business(business_id)
        max_tools = self.get_tool_limit(business_plan)
        if max_tools is not None and count >= max_tools:
            raise CustomToolLimitExceededException(business_id=business_id, max_tools=max_tools)

    def _invalidate_mcp_cache(
        self, business_id: str, *, tool_id: str | None = None, action: str = "custom_tool_change"
    ) -> None:
        if not self._mcp_server_adapter:
            logger.warning(
                "Skipping MCP cache invalidation — McpServerAdapter missing",
                business_id=business_id,
                tool_id=tool_id,
                action=action,
            )
            return
        self._mcp_server_adapter.invalidate_tool_cache(business_id, tool_id=tool_id, action=action)

    def _record_custom_tool_delta(
        self,
        *,
        business_id: str,
        tool_id: str,
        delta: int,
        source: str,
    ) -> None:
        if not self._resource_counter_service:
            return
        self._resource_counter_service.record_delta(
            business_id=business_id,
            resource="custom_tools",
            delta=delta,
            source=source,
            idempotency_key=f"{source}:{tool_id}",
            metadata={"tool_id": tool_id},
        )

    def _record_custom_tool_event(
        self,
        *,
        event_type: str,
        business_id: str,
        tool_id: str,
        source: str,
        idempotency_key: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Stage custom-tool facts for the future MCP event/API boundary."""
        if not self._outbox_service:
            return
        try:
            self._outbox_service.record_event(
                event_type=event_type,
                aggregate_type="custom_tool",
                aggregate_id=tool_id,
                business_id=business_id,
                source=source,
                idempotency_key=idempotency_key or f"{source}:{tool_id}",
                payload={"tool_id": tool_id, **(payload or {})},
            )
        except Exception as exc:
            logger.warning(
                "Custom tool outbox event failed open",
                business_id=business_id,
                tool_id=tool_id,
                event_type=event_type,
                error=str(exc),
            )
