"""Dependency wiring for Business Mode."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from fastapi import Depends, HTTPException, status

from api.v1.auth.dependencies import get_current_user
from container import get_container
from .billing_repositories import (
    BillingProfileRepository,
    CheckoutIntentRepository,
    EnterpriseInquiryRepository,
    InvoiceRecordRepository,
    PaymentRecordRepository,
    PlanChangeRequestRepository,
    WebhookEventRepository,
)
from .entitlement_service import EntitlementService
from .payment_service import PaymentService
from .plan_service import PlanService
from .rate_limit_service import RateLimitService
from .resource_counter_service import BusinessModeResourceCounterService
from .repositories import (
    AccessGrantRepository,
    PlanConfigRepository,
    RateLimitRepository,
    SubscriptionRepository,
    UsageRepository,
)
from .subscription_service import SubscriptionService
from .usage_service import UsageService
from .razorpay_adapter import RazorpayAdapter


@dataclass(frozen=True)
class BusinessModeScope:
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
    ) -> "BusinessModeScope":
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


@dataclass(frozen=True)
class BusinessModeBundle:
    plan_service: PlanService
    usage_service: UsageService
    rate_limit_service: RateLimitService
    resource_counter_service: BusinessModeResourceCounterService
    entitlement_service: EntitlementService
    subscription_service: SubscriptionService
    payment_service: PaymentService


@lru_cache
def get_plan_service() -> PlanService:
    """Return the lightweight plan catalog service.

    Keep plan catalog reads off the full Business Mode bundle so public pricing
    and plan-picker surfaces do not pay for entitlement repositories or legacy
    business lookups on cold start.
    """
    container = get_container()
    return PlanService(PlanConfigRepository(container.mongodb))


@lru_cache
def get_business_mode_bundle() -> BusinessModeBundle:
    """Build Business Mode services once per warm runtime.

    This mirrors the main app container. Repository instances hold MongoDB
    collection handles from the shared adapter, so any future Mongo lifecycle
    change must clear this cache during reconnect/reconfigure.
    """
    container = get_container()
    sub_repo = SubscriptionRepository(container.mongodb)
    grant_repo = AccessGrantRepository(container.mongodb)
    usage_repo = UsageRepository(container.mongodb)
    rate_limit_repo = RateLimitRepository(container.mongodb)
    checkout_repo = CheckoutIntentRepository(container.mongodb)
    payment_repo = PaymentRecordRepository(container.mongodb)
    billing_profile_repo = BillingProfileRepository(container.mongodb)
    enterprise_inquiry_repo = EnterpriseInquiryRepository(container.mongodb)
    invoice_repo = InvoiceRecordRepository(container.mongodb)
    webhook_repo = WebhookEventRepository(container.mongodb)
    plan_change_request_repo = PlanChangeRequestRepository(container.mongodb)
    plan_service = get_plan_service()
    usage_service = UsageService(usage_repo, plan_service)
    rate_limit_service = RateLimitService(repo=rate_limit_repo, plan_service=plan_service)
    resource_counter_service = BusinessModeResourceCounterService(usage_repo)
    entitlement_service = EntitlementService(
        plan_service=plan_service,
        usage_service=usage_service,
        usage_repo=usage_repo,
        subscription_repo=sub_repo,
        grant_repo=grant_repo,
        business_repo=container.business_repo,
        context_engine_adapter=container.context_engine_adapter,
        mcp_server_adapter=container.mcp_server_adapter,
    )
    subscription_service = SubscriptionService(
        subscription_repo=sub_repo,
        grant_repo=grant_repo,
        usage_repo=usage_repo,
        plan_service=plan_service,
        context_engine_adapter=container.context_engine_adapter,
        mcp_server_adapter=container.mcp_server_adapter,
    )
    # Keep real Razorpay wired in every runtime. Tests may inject fakes, but
    # production/test-mode behavior should differ only by credentials and the
    # razorpay_test_mode flag.
    provider_adapter = RazorpayAdapter(
        key_id=container.settings.razorpay_key_id,
        key_secret=container.settings.razorpay_key_secret,
        webhook_secret=container.settings.razorpay_webhook_secret,
        is_test_mode=container.settings.razorpay_test_mode,
        checkout_expiry_minutes=container.settings.payment_order_expiry_minutes,
    )
    payment_service = PaymentService(
        plan_service=plan_service,
        subscription_service=subscription_service,
        checkout_repo=checkout_repo,
        payment_repo=payment_repo,
        billing_profile_repo=billing_profile_repo,
        enterprise_inquiry_repo=enterprise_inquiry_repo,
        invoice_repo=invoice_repo,
        webhook_repo=webhook_repo,
        plan_change_request_repo=plan_change_request_repo,
        provider_adapter=provider_adapter,
        settings=container.settings,
    )
    return BusinessModeBundle(
        plan_service,
        usage_service,
        rate_limit_service,
        resource_counter_service,
        entitlement_service,
        subscription_service,
        payment_service,
    )


def get_usage_service() -> UsageService:
    return get_business_mode_bundle().usage_service


def get_rate_limit_service() -> RateLimitService:
    return get_business_mode_bundle().rate_limit_service


def get_resource_counter_service() -> BusinessModeResourceCounterService:
    return get_business_mode_bundle().resource_counter_service


def get_entitlement_service() -> EntitlementService:
    return get_business_mode_bundle().entitlement_service


def get_subscription_service() -> SubscriptionService:
    return get_business_mode_bundle().subscription_service


def get_payment_service() -> PaymentService:
    return get_business_mode_bundle().payment_service


def get_business_mode_scope(current_user: dict = Depends(get_current_user)) -> BusinessModeScope:
    business_id = current_user.get("business_id")
    if not business_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NO_BUSINESS", "message": "Register a business first"},
        )
    return BusinessModeScope.from_user(current_user, business_id=business_id)
