"""Custom-tool capacity handler for Billing Entitlements plan changes."""

from __future__ import annotations

from services.billing_entitlements.ports import CapacityResourceHandlerPort, ResourceCounterPort
from services.tools.ports import CustomToolRegistryPort


class CustomToolCapacityHandler(CapacityResourceHandlerPort):
    """Owns plan-disable/restore behavior for MCP-backed custom tools."""

    resource = "custom_tools"

    def __init__(
        self,
        repo: CustomToolRegistryPort,
        resource_counter: ResourceCounterPort,
    ):
        self._repo = repo
        self._resource_counter = resource_counter

    def enforce_limit(self, business_id: str, limit: int) -> int:
        if limit == -1:
            self._repair_count(business_id, "CustomToolCapacityHandler.enforce_limit")
            return 0
        tool_ids = self._repo.find_enabled_custom_tool_ids_after_limit(business_id, keep_limit=limit)
        changed = self._repo.mark_custom_tools_plan_disabled(business_id, tool_ids)
        self._repair_count(business_id, "CustomToolCapacityHandler.enforce_limit")
        return changed

    def restore_limit(self, business_id: str, limit: int) -> int:
        slots = None
        if limit != -1:
            slots = max(int(limit) - int(self._repo.count_enabled_by_business(business_id)), 0)
            if slots == 0:
                self._repair_count(business_id, "CustomToolCapacityHandler.restore_limit")
                return 0
        tool_ids = self._repo.find_plan_disabled_custom_tool_ids(business_id, limit=slots)
        changed = self._repo.restore_plan_disabled_custom_tools(business_id, tool_ids)
        self._repair_count(business_id, "CustomToolCapacityHandler.restore_limit")
        return changed

    def _repair_count(self, business_id: str, source: str) -> None:
        self._resource_counter.repair_count(
            business_id=business_id,
            resource=self.resource,
            count=self._repo.count_by_business(business_id),
            source=source,
        )
