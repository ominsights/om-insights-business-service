"""Authenticated payment and billing routes for Business Mode."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from shared_layer.exceptions import api_handler

from .billing_models import BillingProfileRequest, CreateCheckoutRequest
from .dependencies import BusinessModeScope, get_business_mode_bundle, get_business_mode_scope, get_payment_service
from .guards import rate_limit_http_exception
from .payment_service import PaymentService

router = APIRouter(prefix="/businesses", tags=["business-mode-payments"])


@router.post(
    "/me/subscription/checkout",
    status_code=status.HTTP_201_CREATED,
    summary="Create subscription checkout",
)
@api_handler()
def create_subscription_checkout(
    request: Annotated[CreateCheckoutRequest, Body()],
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
):
    try:
        bundle = get_business_mode_bundle()
        plan_code, _, _, _ = bundle.entitlement_service.resolve_effective_plan(
            scope.business_id,
            user_id=scope.user_id,
        )
        rate_decision = bundle.rate_limit_service.check_and_increment(
            business_id=scope.business_id,
            user_id=scope.user_id,
            action_key="create_checkout",
            plan_code=plan_code,
        )
        if not rate_decision.allowed:
            raise rate_limit_http_exception(rate_decision)
        intent = payment_service.create_checkout(
            business_id=scope.business_id,
            user_id=scope.user_id,
            plan_code=request.plan_code,
            billing_cycle=request.billing_cycle,
            current_plan_code=plan_code,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "CHECKOUT_NOT_AVAILABLE", "message": str(exc)},
        ) from exc
    return {"success": True, "data": {"checkout": intent.model_dump(mode="json")}}


@router.get("/me/billing-profile", summary="Get billing profile")
@router.get("/me/subscription/billing-profile", include_in_schema=False)
@api_handler()
def get_billing_profile(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
):
    profile = payment_service.get_billing_profile(scope.business_id)
    return {"success": True, "data": {"billing_profile": profile.model_dump(mode="json") if profile else None}}


@router.put("/me/billing-profile", summary="Update billing profile")
@router.put("/me/subscription/billing-profile", include_in_schema=False)
@api_handler()
def update_billing_profile(
    request: Annotated[BillingProfileRequest, Body()],
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
):
    try:
        profile = payment_service.upsert_billing_profile(
            scope.business_id,
            request.model_dump(exclude_unset=True),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_BILLING_PROFILE", "message": str(exc)},
        ) from exc
    return {"success": True, "data": {"billing_profile": profile.model_dump(mode="json")}}


@router.get("/me/payments", summary="List payment history")
@router.get("/me/subscription/payments", include_in_schema=False)
@api_handler()
def list_payments(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
    limit: int = Query(default=50, ge=1, le=100),
):
    payments = payment_service.list_payments(scope.business_id, limit=limit)
    return {"success": True, "data": {"payments": [payment.model_dump(mode="json") for payment in payments]}}


@router.get("/me/invoices", summary="List invoice history")
@router.get("/me/subscription/invoices", include_in_schema=False)
@api_handler()
def list_invoices(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
    limit: int = Query(default=50, ge=1, le=100),
):
    invoices = payment_service.list_invoices(scope.business_id, limit=limit)
    return {"success": True, "data": {"invoices": [invoice.model_dump(mode="json") for invoice in invoices]}}
