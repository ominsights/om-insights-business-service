"""FastAPI entitlement guards."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Depends, HTTPException, status

from exceptions import EntitlementDeniedException

from .dependencies import BusinessModeScope, get_business_mode_bundle, get_business_mode_scope
from .models import EntitlementDecision, RateLimitDecision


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
    scope: BusinessModeScope,
    metadata: dict[str, Any] | None = None,
) -> EntitlementDecision:
    bundle = get_business_mode_bundle()
    idempotency_key = str((metadata or {}).get("idempotency_key") or "").strip() or None
    decision = bundle.entitlement_service.can_perform(
        business_id=scope.business_id,
        user_id=scope.user_id,
        user_role=scope.user_role,
        action_key=action_key,
        metadata=metadata,
    )
    if not decision.allowed:
        raise entitlement_exception(decision)
    rate_decision = bundle.rate_limit_service.check_and_increment(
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
    scope: BusinessModeScope,
    cost_units: int | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    bundle = get_business_mode_bundle()
    plan_code, _, _, _ = bundle.entitlement_service.resolve_effective_plan(
        scope.business_id,
        user_id=scope.user_id,
    )
    bundle.usage_service.record_usage(
        business_id=scope.business_id,
        user_id=scope.user_id,
        action_key=action_key,
        plan_code=plan_code,
        cost_units=cost_units,
        metadata=metadata,
    )


def require_entitlement(action_key: str) -> Callable[..., EntitlementDecision]:
    async def guard(scope: BusinessModeScope = Depends(get_business_mode_scope)) -> EntitlementDecision:
        decision = check_entitlement(action_key=action_key, scope=scope)
        record_entitled_usage(action_key=action_key, scope=scope)
        return decision

    return guard
