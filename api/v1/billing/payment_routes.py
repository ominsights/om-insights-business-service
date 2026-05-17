"""Authenticated payment and billing routes for Business Mode.

Routes are thin HTTP shells. Plan lookup, rate limiting, checkout creation, and
billing persistence are owned by injected Business Mode services.
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from shared_layer.exceptions import api_handler

from api.v1.billing.dependencies import (
    BusinessModeScope,
    get_business_mode_scope,
    get_entitlement_service,
    get_payment_service,
    get_rate_limit_service,
    rate_limit_http_exception,
)
from models.business_mode.billing_models import (
    BillingProfileRequest,
    ConfirmCheckoutRequest,
    CreateCheckoutRequest,
    CreateDowngradeRequest,
    EnterpriseInquiryRequest,
)
from services.business_mode.entitlement_service import EntitlementService
from services.business_mode.payment_service import PaymentService
from services.business_mode.rate_limit_service import RateLimitService

router = APIRouter(prefix="/businesses", tags=["business-mode-payments"])


def payment_http_exception(
    exc: ValueError,
    *,
    default_code: str,
    default_status_code: int = status.HTTP_422_UNPROCESSABLE_ENTITY,
) -> HTTPException:
    """Translate payment-domain/provider failures into the public error envelope."""
    status_code = getattr(exc, "status_code", default_status_code)
    try:
        status_code = int(status_code)
    except (TypeError, ValueError):
        status_code = default_status_code
    code = str(getattr(exc, "code", default_code) or default_code)
    message = str(getattr(exc, "message", str(exc)) or str(exc))
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
    )


@router.post(
    "/me/subscription/checkout",
    status_code=status.HTTP_201_CREATED,
    summary="Create subscription checkout",
)
@api_handler()
def create_subscription_checkout(
    request: Annotated[CreateCheckoutRequest, Body()],
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    entitlement_service: EntitlementService = Depends(get_entitlement_service),
    rate_limit_service: RateLimitService = Depends(get_rate_limit_service),
    payment_service: PaymentService = Depends(get_payment_service),
):
    try:
        plan_code, _, _, _ = entitlement_service.resolve_effective_plan(
            scope.business_id,
            user_id=scope.user_id,
        )
        rate_decision = rate_limit_service.check_and_increment(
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
        raise payment_http_exception(exc, default_code="CHECKOUT_NOT_AVAILABLE") from exc
    return {"success": True, "data": {"checkout": intent.model_dump(mode="json")}}


@router.post(
    "/me/subscription/checkout/confirm",
    summary="Confirm Razorpay checkout payment",
)
@api_handler()
def confirm_subscription_checkout(
    request: Annotated[ConfirmCheckoutRequest, Body()],
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
):
    try:
        result = payment_service.confirm_checkout_payment(
            business_id=scope.business_id,
            user_id=scope.user_id,
            provider_order_id=request.razorpay_order_id,
            provider_payment_id=request.razorpay_payment_id,
            provider_signature=request.razorpay_signature,
        )
    except ValueError as exc:
        raise payment_http_exception(
            exc,
            default_code="CHECKOUT_CONFIRMATION_FAILED",
        ) from exc
    return {"success": True, "data": result}


@router.post(
    "/me/subscription/downgrade-request",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request subscription downgrade at renewal",
)
@api_handler()
def request_subscription_downgrade(
    request: Annotated[CreateDowngradeRequest, Body()],
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    entitlement_service: EntitlementService = Depends(get_entitlement_service),
    rate_limit_service: RateLimitService = Depends(get_rate_limit_service),
    payment_service: PaymentService = Depends(get_payment_service),
):
    try:
        plan_code, _, _, _ = entitlement_service.resolve_effective_plan(
            scope.business_id,
            user_id=scope.user_id,
        )
        rate_decision = rate_limit_service.check_and_increment(
            business_id=scope.business_id,
            user_id=scope.user_id,
            action_key="create_checkout",
            plan_code=plan_code,
        )
        if not rate_decision.allowed:
            raise rate_limit_http_exception(rate_decision)
        plan_change_request = payment_service.request_downgrade(
            business_id=scope.business_id,
            user_id=scope.user_id,
            target_plan_code=request.target_plan_code,
            current_plan_code=plan_code,
        )
    except ValueError as exc:
        raise payment_http_exception(
            exc,
            default_code="DOWNGRADE_REQUEST_NOT_AVAILABLE",
        ) from exc
    return {
        "success": True,
        "data": {"plan_change_request": plan_change_request.model_dump(mode="json")},
    }


@router.post(
    "/me/subscription/enterprise-inquiry",
    status_code=status.HTTP_201_CREATED,
    summary="Create Enterprise plan inquiry",
)
@api_handler()
def create_enterprise_inquiry(
    request: Annotated[EnterpriseInquiryRequest, Body()],
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    entitlement_service: EntitlementService = Depends(get_entitlement_service),
    rate_limit_service: RateLimitService = Depends(get_rate_limit_service),
    payment_service: PaymentService = Depends(get_payment_service),
):
    try:
        plan_code, _, _, _ = entitlement_service.resolve_effective_plan(
            scope.business_id,
            user_id=scope.user_id,
        )
        rate_decision = rate_limit_service.check_and_increment(
            business_id=scope.business_id,
            user_id=scope.user_id,
            action_key="enterprise_inquiry",
            plan_code=plan_code,
        )
        if not rate_decision.allowed:
            raise rate_limit_http_exception(rate_decision)
        inquiry = payment_service.create_enterprise_inquiry(
            business_id=scope.business_id,
            user_id=scope.user_id,
            current_plan_code=plan_code,
            request=request,
        )
    except ValueError as exc:
        raise payment_http_exception(
            exc,
            default_code="ENTERPRISE_INQUIRY_INVALID",
        ) from exc
    return {
        "success": True,
        "data": {"enterprise_inquiry": inquiry.model_dump(mode="json")},
    }


@router.get("/me/billing-profile", summary="Get billing profile")
@router.get("/me/subscription/billing-profile", include_in_schema=False)
@api_handler()
def get_billing_profile(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
):
    profile = payment_service.get_billing_profile(scope.business_id)
    return {
        "success": True,
        "data": {
            "billing_profile": profile.model_dump(mode="json") if profile else None
        },
    }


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
        raise payment_http_exception(exc, default_code="INVALID_BILLING_PROFILE") from exc
    return {
        "success": True,
        "data": {"billing_profile": profile.model_dump(mode="json")},
    }


@router.get("/me/payments", summary="List payment history")
@router.get("/me/subscription/payments", include_in_schema=False)
@api_handler()
def list_payments(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
    limit: int = Query(default=50, ge=1, le=100),
):
    payments = payment_service.list_payments(scope.business_id, limit=limit)
    return {
        "success": True,
        "data": {"payments": [payment.model_dump(mode="json") for payment in payments]},
    }


@router.get("/me/invoices", summary="List invoice history")
@router.get("/me/subscription/invoices", include_in_schema=False)
@api_handler()
def list_invoices(
    scope: BusinessModeScope = Depends(get_business_mode_scope),
    payment_service: PaymentService = Depends(get_payment_service),
    limit: int = Query(default=50, ge=1, le=100),
):
    invoices = payment_service.list_invoices(scope.business_id, limit=limit)
    return {
        "success": True,
        "data": {"invoices": [invoice.model_dump(mode="json") for invoice in invoices]},
    }
