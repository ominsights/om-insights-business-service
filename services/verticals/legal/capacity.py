"""Legal capacity handler for Business Mode plan changes."""

from __future__ import annotations

from repositories.verticals.legal import LegalMatterRepository
from services.ports.outbound.business_mode import ResourceCounterPort


class LegalMatterCapacityHandler:
    """Owns plan-lock/restore behavior for active Legal matters."""

    resource = "active_matters"

    def __init__(
        self,
        repo: LegalMatterRepository,
        resource_counter: ResourceCounterPort,
    ):
        self._repo = repo
        self._resource_counter = resource_counter

    def enforce_limit(self, business_id: str, limit: int) -> int:
        changed = self._repo.mark_over_limit_matters(business_id, limit)
        self._repair_count(business_id, "LegalMatterCapacityHandler.enforce_limit")
        return changed

    def restore_limit(self, business_id: str, limit: int) -> int:
        changed = self._repo.restore_over_limit_matters(business_id, limit)
        self._repair_count(business_id, "LegalMatterCapacityHandler.restore_limit")
        return changed

    def _repair_count(self, business_id: str, source: str) -> None:
        self._resource_counter.repair_count(
            business_id=business_id,
            resource=self.resource,
            count=self._repo.count_active_capacity_matters(business_id),
            source=source,
        )
