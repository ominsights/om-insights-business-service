"""Legal capacity handler for Billing Entitlements plan changes."""

from __future__ import annotations

from repositories.verticals.legal import LegalMatterRepository
from services.billing_entitlements.ports import CapacityResourceHandlerPort
from services.verticals.legal.policies.matter_status_policy import counts_against_active_matter_limit
from services.verticals.legal.ports import LegalResourceCounterPort

_CAPACITY_STATUSES = tuple(status for status in ("active", "stayed") if counts_against_active_matter_limit(status))


class LegalMatterCapacityHandler(CapacityResourceHandlerPort):
    """Owns plan-lock/restore behavior for active Legal matters."""

    resource = "active_matters"

    def __init__(
        self,
        repo: LegalMatterRepository,
        resource_counter: LegalResourceCounterPort,
    ):
        self._repo = repo
        self._resource_counter = resource_counter

    def enforce_limit(self, business_id: str, limit: int) -> int:
        if limit == -1:
            self._repair_count(business_id, "LegalMatterCapacityHandler.enforce_limit")
            return 0
        candidates = self._repo.find_active_matter_lock_candidates(
            business_id,
            statuses=_CAPACITY_STATUSES,
            keep_limit=limit,
        )
        changed = self._repo.mark_matters_plan_locked(business_id, candidates)
        self._repair_count(business_id, "LegalMatterCapacityHandler.enforce_limit")
        return changed

    def restore_limit(self, business_id: str, limit: int) -> int:
        slots = None
        if limit != -1:
            active_count = self._repo.count_active_matters_by_statuses(business_id, _CAPACITY_STATUSES)
            slots = max(int(limit) - int(active_count), 0)
            if slots == 0:
                self._repair_count(business_id, "LegalMatterCapacityHandler.restore_limit")
                return 0
        candidates = self._repo.find_plan_locked_matter_candidates(business_id, limit=slots)
        changed = self._repo.restore_plan_locked_matters(business_id, candidates)
        self._repair_count(business_id, "LegalMatterCapacityHandler.restore_limit")
        return changed

    def _repair_count(self, business_id: str, source: str) -> None:
        self._resource_counter.repair_count(
            business_id=business_id,
            resource=self.resource,
            count=self._repo.count_active_matters_by_statuses(business_id, _CAPACITY_STATUSES),
            source=source,
        )
