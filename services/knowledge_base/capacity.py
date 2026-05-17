"""Knowledge Base capacity handler for Billing Entitlements plan changes."""

from __future__ import annotations

from repositories.knowledge_base import KnowledgeBaseRepository
from services.billing_entitlements.ports import CapacityResourceHandlerPort, ResourceCounterPort


class KnowledgeBaseCapacityHandler(CapacityResourceHandlerPort):
    """Owns plan-disable/restore behavior for active KB entries."""

    resource = "kb_entries"

    def __init__(
        self,
        repo: KnowledgeBaseRepository,
        resource_counter: ResourceCounterPort,
    ):
        self._repo = repo
        self._resource_counter = resource_counter

    def enforce_limit(self, business_id: str, limit: int) -> int:
        if limit == -1:
            self._repair_count(business_id, "KnowledgeBaseCapacityHandler.enforce_limit")
            return 0
        entry_ids = self._repo.find_active_entry_ids_after_limit(business_id, keep_limit=limit)
        changed = self._repo.mark_entries_plan_disabled(business_id, entry_ids)
        self._repair_count(business_id, "KnowledgeBaseCapacityHandler.enforce_limit")
        return changed

    def restore_limit(self, business_id: str, limit: int) -> int:
        slots = None
        if limit != -1:
            slots = max(int(limit) - int(self._repo.count_active(business_id)), 0)
            if slots == 0:
                self._repair_count(business_id, "KnowledgeBaseCapacityHandler.restore_limit")
                return 0
        entry_ids = self._repo.find_plan_disabled_entry_ids(business_id, limit=slots)
        changed = self._repo.restore_plan_disabled_entries(business_id, entry_ids)
        self._repair_count(business_id, "KnowledgeBaseCapacityHandler.restore_limit")
        return changed

    def _repair_count(self, business_id: str, source: str) -> None:
        self._resource_counter.repair_count(
            business_id=business_id,
            resource=self.resource,
            count=self._repo.count_active(business_id),
            source=source,
        )
