"""Custom-tool capacity handler for Business Mode plan changes."""

from __future__ import annotations

from repositories.tools import CustomToolRepository
from services.ports.outbound.business_mode import ResourceCounterPort


class CustomToolCapacityHandler:
    """Owns plan-disable/restore behavior for MCP-backed custom tools."""

    resource = "custom_tools"

    def __init__(
        self,
        repo: CustomToolRepository,
        resource_counter: ResourceCounterPort,
    ):
        self._repo = repo
        self._resource_counter = resource_counter

    def enforce_limit(self, business_id: str, limit: int) -> int:
        changed = self._repo.deactivate_over_limit_tools(business_id, limit)
        self._repair_count(business_id, "CustomToolCapacityHandler.enforce_limit")
        return changed

    def restore_limit(self, business_id: str, limit: int) -> int:
        changed = self._repo.restore_over_limit_tools(business_id, limit)
        self._repair_count(business_id, "CustomToolCapacityHandler.restore_limit")
        return changed

    def _repair_count(self, business_id: str, source: str) -> None:
        self._resource_counter.repair_count(
            business_id=business_id,
            resource=self.resource,
            count=self._repo.count_by_business(business_id),
            source=source,
        )
