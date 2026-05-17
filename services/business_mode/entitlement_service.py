"""Route-facing Business Mode entitlement service facade."""

from __future__ import annotations

from typing import Any

from repositories.business_mode import (
    AccessGrantRepository,
    ResourceCountRepository,
    SubscriptionRepository,
)
from services.business_mode.capacity_service import CapacityEnforcementService
from services.business_mode.entitlements.decisions import EntitlementDecisionsMixin
from services.business_mode.entitlements.resolution import EntitlementResolutionMixin
from services.business_mode.entitlements.snapshots import EntitlementSnapshotsMixin
from services.business_mode.plan_service import PlanService
from services.business_mode.usage_service import UsageService
from services.business_mode.ports import EntitlementDecisionPort


class EntitlementService(
    EntitlementResolutionMixin,
    EntitlementDecisionsMixin,
    EntitlementSnapshotsMixin,
    EntitlementDecisionPort,
):
    """Resolves effective plan and answers can/cannot decisions."""

    LEGACY_PLAN_CACHE_TTL_SECONDS = 30

    def __init__(
        self,
        *,
        plan_service: PlanService,
        usage_service: UsageService,
        resource_count_repo: ResourceCountRepository,
        subscription_repo: SubscriptionRepository,
        grant_repo: AccessGrantRepository,
        capacity_enforcement_service: CapacityEnforcementService | None = None,
        business_repo: Any | None = None,
        context_engine_adapter: Any | None = None,
        mcp_server_adapter: Any | None = None,
    ):
        self._plan_service = plan_service
        self._usage_service = usage_service
        self._resource_count_repo = resource_count_repo
        self._subscription_repo = subscription_repo
        self._grant_repo = grant_repo
        self._capacity_enforcement_service = capacity_enforcement_service
        self._business_repo = business_repo
        self._context_engine_adapter = context_engine_adapter
        self._mcp_server_adapter = mcp_server_adapter
        self._legacy_plan_cache: dict[str, tuple[float, str | None]] = {}
