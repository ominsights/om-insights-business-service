"""Billing Entitlements resource counter contract for verticals and core features."""

from __future__ import annotations

from typing import Any

from repositories.billing_entitlements import ResourceCountRepository
from services.billing_entitlements.ports import ResourceCounterPort


class BillingResourceCounterService(ResourceCounterPort):
    """Owns mutation-updated resource counts used by paid entitlement checks."""

    def __init__(self, resource_count_repo: ResourceCountRepository):
        self._resource_count_repo = resource_count_repo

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
        doc = self._resource_count_repo.record_resource_delta(
            business_id=business_id,
            resource=resource,
            delta=delta,
            source=source,
            idempotency_key=idempotency_key,
            metadata=metadata,
        )
        return int(doc.get("count") or 0)

    def repair_count(self, *, business_id: str, resource: str, count: int, source: str) -> int:
        doc = self._resource_count_repo.set_resource_count(
            business_id=business_id,
            resource=resource,
            count=count,
            source=source,
        )
        return int(doc.get("count") or 0)
