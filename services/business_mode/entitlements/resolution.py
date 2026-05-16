"""Business Mode entitlement resolution methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.business_mode.entitlements.dependencies import *


class EntitlementResolutionMixin:
    """Internal service slice mixed into the public facade."""

    def resolve_effective_plan(
        self,
        business_id: str,
        *,
        user_id: str | None = None,
        legacy_plan: str | None = None,
        now: datetime | None = None,
    ) -> tuple[
        PlanCode, SubscriptionStatus, SubscriptionRecord | None, AccessGrant | None
    ]:
        current = now or datetime.now(timezone.utc)
        grant_future = _SNAPSHOT_EXECUTOR.submit(
            self._grant_repo.find_active,
            business_id,
            user_id=user_id,
            now=current,
        )
        subscription_future = _SNAPSHOT_EXECUTOR.submit(
            self._subscription_repo.find_by_business, business_id
        )
        legacy_future = (
            None
            if legacy_plan is not None
            else _SNAPSHOT_EXECUTOR.submit(self._legacy_plan_for_business, business_id)
        )

        grants = [
            AccessGrant.model_validate(self._strip_id(doc))
            for doc in grant_future.result()
        ]
        best_grant = self._best_grant(grants)

        sub_doc = subscription_future.result()
        subscription = (
            SubscriptionRecord.model_validate(self._strip_id(sub_doc))
            if sub_doc
            else None
        )

        candidates: list[tuple[PlanCode, SubscriptionStatus, int, str]] = [
            (PlanCode.FREE, SubscriptionStatus.FREE, 0, "free")
        ]
        if subscription and subscription.is_usable(current):
            candidates.append(
                (subscription.plan_code, subscription.status, 2, "subscription")
            )
        if best_grant:
            candidates.append(
                (best_grant.plan_code, SubscriptionStatus.ACTIVE, 1, "grant")
            )

        fallback = (
            legacy_plan
            if legacy_plan is not None
            else legacy_future.result() if legacy_future else None
        )
        fallback_code = self._plan_service.normalize_plan_code(fallback)
        if subscription is None and fallback_code in {
            PlanCode.PROFESSIONAL,
            PlanCode.CHAMBERS,
            PlanCode.ENTERPRISE,
        }:
            candidates.append((fallback_code, SubscriptionStatus.ACTIVE, 0, "legacy"))

        plan_code, status, _, source = max(
            candidates,
            key=lambda item: (PLAN_ORDER[item[0].value], item[2]),
        )
        if subscription and not subscription.is_usable(current):
            self._enforce_effective_capacity_after_access_drop(
                business_id=business_id,
                effective_plan_code=plan_code,
                previous_plan_code=subscription.plan_code,
            )
        selected_grant = (
            best_grant
            if best_grant and source == "grant"
            else (best_grant if best_grant else None)
        )
        return plan_code, status, subscription, selected_grant

    def _best_grant(self, grants: list[AccessGrant]) -> AccessGrant | None:
        if not grants:
            return None
        return max(
            grants,
            key=lambda item: (PLAN_ORDER[item.plan_code.value], item.expires_at),
        )

    def _legacy_plan_for_business(self, business_id: str) -> str | None:
        if not self._business_repo:
            return None
        cached = self._legacy_plan_cache.get(business_id)
        current = monotonic()
        if cached and current - cached[0] < self.LEGACY_PLAN_CACHE_TTL_SECONDS:
            return cached[1]
        business = self._business_repo.get_by_id(business_id)
        plan = getattr(business, "plan", None) if business else None
        self._legacy_plan_cache[business_id] = (current, plan)
        return plan

    def _strip_id(self, doc: dict[str, Any] | None) -> dict[str, Any]:
        payload = dict(doc or {})
        payload.pop("_id", None)
        return payload
