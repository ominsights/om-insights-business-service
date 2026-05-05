"""Business Mode API routes."""

from typing import Annotated
from pydantic import BaseModel, Field
from fastapi import APIRouter, Body, Depends, HTTPException, status

from api.v1.auth.dependencies import get_current_admin
from shared_layer.exceptions import api_handler

from .dependencies import (
    BusinessModeScope,
    get_business_mode_scope,
    get_entitlement_service,
    get_plan_service,
    get_subscription_service,
)
from .enums import GrantType, PlanCode
from .entitlement_service import EntitlementService
from .plan_service import PlanService
from .subscription_service import SubscriptionService

router = APIRouter(prefix="/businesses", tags=["business-mode"])


class CreateAccessGrantRequest(BaseModel):
    target_business_id: str | None = Field(default=None, description="Admin-only override target")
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


@router.get("/me/subscription", summary="Get current subscription and entitlement snapshot")
@api_handler()
def get_subscription(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    entitlement_service: EntitlementService = Depends(get_entitlement_service),
):
    snapshot = entitlement_service.get_snapshot(
        scope.business_id,
        user_id=scope.user_id,
        user_role=scope.user_role,
    )
    subscription = snapshot.subscription
    renews_at = subscription.period_end if subscription else None
    return {
        "success": True,
        "data": {
            "plan": snapshot.effective_plan.value,
            "status": snapshot.status.value,
            "renews_at": renews_at.isoformat() if renews_at else None,
            "entitlements": {
                key: value.model_dump(mode="json") for key, value in snapshot.usage.items()
            },
            "limits": snapshot.limits,
            "active_grant": snapshot.active_grant.model_dump(mode="json") if snapshot.active_grant else None,
            "subscription": subscription.model_dump(mode="json") if subscription else None,
            "recommended_upgrade": None,
        },
    }


@router.get("/me/usage", summary="Get current usage snapshot")
@api_handler()
def get_usage(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    entitlement_service: EntitlementService = Depends(get_entitlement_service),
):
    snapshot = entitlement_service.get_snapshot(
        scope.business_id,
        user_id=scope.user_id,
        user_role=scope.user_role,
    )
    return {
        "success": True,
        "data": {
            "plan": snapshot.effective_plan.value,
            "status": snapshot.status.value,
            "usage": {key: value.model_dump(mode="json") for key, value in snapshot.usage.items()},
        },
    }


@router.post("/me/subscription/access-grant", status_code=status.HTTP_201_CREATED, summary="Create access grant")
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
            detail={"code": "MISSING_BUSINESS", "message": "A target business is required"},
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
        raise HTTPException(status_code=422, detail={"code": "INVALID_GRANT", "message": str(exc)}) from exc
    return {"success": True, "data": {"grant": grant.model_dump(mode="json")}}
