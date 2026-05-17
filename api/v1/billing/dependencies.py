"""Billing Entitlements and entitlement dependencies.

Billing routes and plan-gated owner routes import from here. The business
decisions still live in `services/billing_entitlements/*`; this module only provides
FastAPI request context, container-backed service providers, and guard helpers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Depends, HTTPException, status

from api.v1.auth.dependencies import get_current_user
from container import get_container
from exceptions import EntitlementDeniedException
from models.billing_entitlements.models import EntitlementDecision, RateLimitDecision
from services.billing_entitlements.entitlement_service import EntitlementService
from services.billing_entitlements.payment_service import PaymentService
from services.billing_entitlements.plan_service import PlanService
from services.billing_entitlements.rate_limit_service import RateLimitService
from services.billing_entitlements.resource_counter_service import (
    BillingResourceCounterService,
)
from services.billing_entitlements.subscription_service import SubscriptionService
from services.billing_entitlements.usage_service import UsageService


@dataclass(frozen=True)
class BillingScope:
    business_id: str
    user_id: str | None
    user_role: str
    user: dict[str, Any]

    @classmethod
    def from_user(
        cls,
        current_user: dict[str, Any],
        *,
        business_id: str | None = None,
        user_id: str | None = None,
        user_role: str | None = None,
    ) -> "BillingScope":
        """Build the canonical entitlement scope from trusted auth claims.

        Keep identity extraction here so future team/RBAC changes do not fork
        across every gated route.
        """
        return cls(
            business_id=business_id or current_user.get("business_id") or "",
            user_id=user_id or current_user.get("sub") or current_user.get("user_id") or current_user.get("id"),
            user_role=user_role or current_user.get("role") or "owner",
            user=current_user,
        )


def get_plan_service() -> PlanService:
    return get_container().billing_entitlements_plan_service


def get_usage_service() -> UsageService:
    return get_container().billing_entitlements_usage_service


def get_rate_limit_service() -> RateLimitService:
    return get_container().billing_entitlements_rate_limit_service


def get_resource_counter_service() -> BillingResourceCounterService:
    return get_container().billing_entitlements_resource_counter_service


def get_entitlement_service() -> EntitlementService:
    return get_container().billing_entitlements_entitlement_service


def get_subscription_service() -> SubscriptionService:
    return get_container().billing_entitlements_subscription_service


def get_payment_service() -> PaymentService:
    return get_container().billing_entitlements_payment_service


def get_billing_scope(
    current_user: dict = Depends(get_current_user),
) -> BillingScope:
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NO_BUSINESS", "message": "Register a business first"},
        )
    return BillingScope.from_user(current_user, business_id=business_id)


def entitlement_exception(decision: EntitlementDecision) -> EntitlementDeniedException:
    return EntitlementDeniedException(decision.denial_detail())


def rate_limit_http_exception(decision: RateLimitDecision) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=decision.denial_detail(),
        headers={"Retry-After": str(decision.retry_after_seconds)},
    )


def check_entitlement(
    *,
    action_key: str,
    scope: BillingScope,
    metadata: dict[str, Any] | None = None,
) -> EntitlementDecision:
    """Check entitlement and rate limit for a trusted BillingScope."""
    idempotency_key = str((metadata or {}).get("idempotency_key") or "").strip() or None
    decision = get_entitlement_service().can_perform(
        business_id=scope.business_id,
        user_id=scope.user_id,
        user_role=scope.user_role,
        action_key=action_key,
        metadata=metadata,
    )
    if not decision.allowed:
        raise entitlement_exception(decision)
    rate_decision = get_rate_limit_service().check_and_increment(
        business_id=scope.business_id,
        user_id=scope.user_id,
        action_key=action_key,
        plan_code=decision.current_plan,
        idempotency_key=idempotency_key,
    )
    if not rate_decision.allowed:
        raise rate_limit_http_exception(rate_decision)
    return decision


def record_entitled_usage(
    *,
    action_key: str,
    scope: BillingScope,
    cost_units: int | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Record post-success usage for an already-authorized action."""
    plan_code, _, _, _ = get_entitlement_service().resolve_effective_plan(
        scope.business_id,
        user_id=scope.user_id,
    )
    get_usage_service().record_usage(
        business_id=scope.business_id,
        user_id=scope.user_id,
        action_key=action_key,
        plan_code=plan_code,
        cost_units=cost_units,
        metadata=metadata,
    )


def require_entitlement(action_key: str) -> Callable[..., EntitlementDecision]:
    async def guard(
        scope: BillingScope = Depends(get_billing_scope),
    ) -> EntitlementDecision:
        decision = check_entitlement(action_key=action_key, scope=scope)
        record_entitled_usage(action_key=action_key, scope=scope)
        return decision

    return guard
