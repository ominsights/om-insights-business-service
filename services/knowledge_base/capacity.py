"""Knowledge Base capacity handler for Business Mode plan changes."""

from __future__ import annotations

from repositories.knowledge_base import KnowledgeBaseRepository
from services.ports.outbound.business_mode import ResourceCounterPort


class KnowledgeBaseCapacityHandler:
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
        changed = self._repo.deactivate_over_limit_entries(business_id, limit)
        self._repair_count(business_id, "KnowledgeBaseCapacityHandler.enforce_limit")
        return changed

    def restore_limit(self, business_id: str, limit: int) -> int:
        changed = self._repo.restore_over_limit_entries(business_id, limit)
        self._repair_count(business_id, "KnowledgeBaseCapacityHandler.restore_limit")
        return changed

    def _repair_count(self, business_id: str, source: str) -> None:
        self._resource_counter.repair_count(
            business_id=business_id,
            resource=self.resource,
            count=self._repo.count_active(business_id),
            source=source,
        )
