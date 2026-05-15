"""Billing and entitlement API routes.

The URLs stay under `/v1/businesses/me/*` for the owner workspace contract, but
the business rules live in `services/business_mode` and are injected here.
"""

from time import perf_counter
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, status
from pydantic import BaseModel, Field
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

from api.v1.auth.dependencies import get_current_admin
from api.v1.billing.dependencies import (
    BusinessModeScope,
    get_business_mode_scope,
    get_entitlement_service,
    get_payment_service,
    get_plan_service,
    get_subscription_service,
)
from models.business_mode.enums import GrantType, PlanCode
from services.business_mode.entitlement_service import EntitlementService
from services.business_mode.payment_service import PaymentService
from services.business_mode.plan_service import PlanService
from services.business_mode.subscription_service import SubscriptionService

router = APIRouter(prefix="/businesses", tags=["business-mode"])
logger = StructuredLogger.get_logger("business-service.business-mode")


class CreateAccessGrantRequest(BaseModel):
    target_business_id: str | None = Field(
        default=None, description="Admin-only override target"
    )
    grant_type: GrantType = GrantType.TRIAL
    plan_code: PlanCode = PlanCode.PROFESSIONAL
    duration_days: int = Field(default=14, ge=1, le=730)
    granted_to_user_id: str | None = None
    reason: str | None = Field(default=None, max_length=240)


@router.get("/me/plans", summary="Get plan catalog")
@api_handler()
def get_plans(plan_service: PlanService = Depends(get_plan_service)):
    plans = [plan.model_dump(mode="json") for plan in plan_service.get_catalog()]
    return {"success": True, "data": {"plans": plans}}


@router.get(
    "/me/subscription", summary="Get current subscription and entitlement snapshot"
)
@api_handler()
def get_subscription(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    entitlement_service: EntitlementService = Depends(get_entitlement_service),
    payment_service: PaymentService = Depends(get_payment_service),
):
    started = perf_counter()
    snapshot = entitlement_service.get_snapshot(
        scope.business_id,
        user_id=scope.user_id,
        user_role=scope.user_role,
    )
    pending_plan_change = payment_service.get_pending_downgrade(scope.business_id)
    subscription = snapshot.subscription
    renews_at = subscription.period_end if subscription else None
    response = {
        "success": True,
        "data": {
            "plan": snapshot.effective_plan.value,
            "status": snapshot.status.value,
            "renews_at": renews_at.isoformat() if renews_at else None,
            "entitlements": {
                key: value.model_dump(mode="json")
                for key, value in snapshot.usage.items()
            },
            "limits": snapshot.limits,
            "active_grant": (
                snapshot.active_grant.model_dump(mode="json")
                if snapshot.active_grant
                else None
            ),
            "subscription": (
                subscription.model_dump(mode="json") if subscription else None
            ),
            "pending_plan_change": (
                pending_plan_change.model_dump(mode="json")
                if pending_plan_change
                else None
            ),
            "recommended_upgrade": None,
        },
    }
    logger.info(
        "Business Mode subscription snapshot endpoint completed",
        business_id=scope.business_id,
        user_id=scope.user_id,
        plan=snapshot.effective_plan.value,
        status=snapshot.status.value,
        duration_ms=round((perf_counter() - started) * 1000, 2),
    )
    return response


@router.get("/me/usage", summary="Get current usage snapshot")
@api_handler()
def get_usage(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    entitlement_service: EntitlementService = Depends(get_entitlement_service),
):
    started = perf_counter()
    snapshot = entitlement_service.get_snapshot(
        scope.business_id,
        user_id=scope.user_id,
        user_role=scope.user_role,
    )
    response = {
        "success": True,
        "data": {
            "plan": snapshot.effective_plan.value,
            "status": snapshot.status.value,
            "usage": {
                key: value.model_dump(mode="json")
                for key, value in snapshot.usage.items()
            },
        },
    }
    logger.info(
        "Business Mode usage snapshot endpoint completed",
        business_id=scope.business_id,
        user_id=scope.user_id,
        plan=snapshot.effective_plan.value,
        status=snapshot.status.value,
        duration_ms=round((perf_counter() - started) * 1000, 2),
    )
    return response


@router.post(
    "/me/subscription/access-grant",
    status_code=status.HTTP_201_CREATED,
    summary="Create access grant",
)
@api_handler()
def create_access_grant(
    request: Annotated[CreateAccessGrantRequest, Body()],
    admin_user: dict = Depends(get_current_admin),
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    subscription_service: SubscriptionService = Depends(get_subscription_service),
):
    target_business_id = request.target_business_id or scope.business_id
    if not target_business_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "MISSING_BUSINESS",
                "message": "A target business is required",
            },
        )
    try:
        grant = subscription_service.create_access_grant(
            business_id=target_business_id,
            grant_type=request.grant_type,
            plan_code=request.plan_code,
            duration_days=request.duration_days,
            granted_by=admin_user.get("sub") or admin_user.get("user_id") or "admin",
            granted_to_user_id=request.granted_to_user_id,
            reason=request.reason,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "INVALID_GRANT", "message": str(exc)}
        ) from exc
    return {"success": True, "data": {"grant": grant.model_dump(mode="json")}}
