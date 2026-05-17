"""Billing, entitlement, and durable-resource wiring.

This container makes the future service split explicit: plans/entitlements,
metering/resource counts, subscriptions, and payments are separate internal
bounded areas composed here. The package name is deliberately explicit because
this area owns more than payment collection; it owns plan enforcement too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.billing_entitlements import (
        AccessGrantRepository,
        BillingProfileRepository,
        CheckoutIntentRepository,
        EnterpriseInquiryRepository,
        InvoiceRecordRepository,
        PaymentRecordRepository,
        PlanChangeRequestRepository,
        PlanConfigRepository,
        RateLimitRepository,
        ResourceCountRepository,
        SubscriptionRepository,
        UsageEventRepository,
        UsageSummaryRepository,
        WebhookEventRepository,
    )
    from services.billing_entitlements.capacity_service import CapacityEnforcementService
    from services.billing_entitlements.entitlement_service import EntitlementService
    from services.billing_entitlements.payment_service import PaymentService
    from services.billing_entitlements.plan_service import PlanService
    from services.billing_entitlements.rate_limit_service import RateLimitService
    from services.billing_entitlements.resource_counter_service import BillingResourceCounterService
    from services.billing_entitlements.subscription_service import SubscriptionService
    from services.billing_entitlements.usage_service import UsageService


class BillingEntitlementsContainer:
    """Lazy billing/entitlement dependencies behind one owner-local boundary."""

    def __init__(self, root: "Container"):
        self._root = root
        self._plan_config_repo = None
        self._subscription_repo = None
        self._access_grant_repo = None
        self._usage_event_repo = None
        self._usage_summary_repo = None
        self._resource_count_repo = None
        self._rate_limit_repo = None
        self._checkout_intent_repo = None
        self._payment_record_repo = None
        self._billing_profile_repo = None
        self._invoice_record_repo = None
        self._webhook_event_repo = None
        self._plan_change_request_repo = None
        self._enterprise_inquiry_repo = None
        self._plan_service = None
        self._usage_service = None
        self._rate_limit_service = None
        self._resource_counter_service = None
        self._capacity_enforcement_service = None
        self._entitlement_service = None
        self._subscription_service = None
        self._payment_service = None

    @property
    def plan_config_repo(self) -> "PlanConfigRepository":
        if self._plan_config_repo is None:
            from repositories.billing_entitlements import PlanConfigRepository

            self._plan_config_repo = PlanConfigRepository(self._root.mongodb)
        return self._plan_config_repo

    @property
    def subscription_repo(self) -> "SubscriptionRepository":
        if self._subscription_repo is None:
            from repositories.billing_entitlements import SubscriptionRepository

            self._subscription_repo = SubscriptionRepository(self._root.mongodb)
        return self._subscription_repo

    @property
    def access_grant_repo(self) -> "AccessGrantRepository":
        if self._access_grant_repo is None:
            from repositories.billing_entitlements import AccessGrantRepository

            self._access_grant_repo = AccessGrantRepository(self._root.mongodb)
        return self._access_grant_repo

    @property
    def usage_event_repo(self) -> "UsageEventRepository":
        if self._usage_event_repo is None:
            from repositories.billing_entitlements import UsageEventRepository

            self._usage_event_repo = UsageEventRepository(self._root.mongodb)
        return self._usage_event_repo

    @property
    def usage_summary_repo(self) -> "UsageSummaryRepository":
        if self._usage_summary_repo is None:
            from repositories.billing_entitlements import UsageSummaryRepository

            self._usage_summary_repo = UsageSummaryRepository(self._root.mongodb)
        return self._usage_summary_repo

    @property
    def resource_count_repo(self) -> "ResourceCountRepository":
        if self._resource_count_repo is None:
            from repositories.billing_entitlements import ResourceCountRepository

            self._resource_count_repo = ResourceCountRepository(self._root.mongodb)
        return self._resource_count_repo

    @property
    def rate_limit_repo(self) -> "RateLimitRepository":
        if self._rate_limit_repo is None:
            from repositories.billing_entitlements import RateLimitRepository

            self._rate_limit_repo = RateLimitRepository(self._root.mongodb)
        return self._rate_limit_repo

    @property
    def checkout_intent_repo(self) -> "CheckoutIntentRepository":
        if self._checkout_intent_repo is None:
            from repositories.billing_entitlements import CheckoutIntentRepository

            self._checkout_intent_repo = CheckoutIntentRepository(self._root.mongodb)
        return self._checkout_intent_repo

    @property
    def payment_record_repo(self) -> "PaymentRecordRepository":
        if self._payment_record_repo is None:
            from repositories.billing_entitlements import PaymentRecordRepository

            self._payment_record_repo = PaymentRecordRepository(self._root.mongodb)
        return self._payment_record_repo

    @property
    def billing_profile_repo(self) -> "BillingProfileRepository":
        if self._billing_profile_repo is None:
            from repositories.billing_entitlements import BillingProfileRepository

            self._billing_profile_repo = BillingProfileRepository(self._root.mongodb)
        return self._billing_profile_repo

    @property
    def invoice_record_repo(self) -> "InvoiceRecordRepository":
        if self._invoice_record_repo is None:
            from repositories.billing_entitlements import InvoiceRecordRepository

            self._invoice_record_repo = InvoiceRecordRepository(self._root.mongodb)
        return self._invoice_record_repo

    @property
    def webhook_event_repo(self) -> "WebhookEventRepository":
        if self._webhook_event_repo is None:
            from repositories.billing_entitlements import WebhookEventRepository

            self._webhook_event_repo = WebhookEventRepository(self._root.mongodb)
        return self._webhook_event_repo

    @property
    def plan_change_request_repo(self) -> "PlanChangeRequestRepository":
        if self._plan_change_request_repo is None:
            from repositories.billing_entitlements import PlanChangeRequestRepository

            self._plan_change_request_repo = PlanChangeRequestRepository(self._root.mongodb)
        return self._plan_change_request_repo

    @property
    def enterprise_inquiry_repo(self) -> "EnterpriseInquiryRepository":
        if self._enterprise_inquiry_repo is None:
            from repositories.billing_entitlements import EnterpriseInquiryRepository

            self._enterprise_inquiry_repo = EnterpriseInquiryRepository(self._root.mongodb)
        return self._enterprise_inquiry_repo

    @property
    def plan_service(self) -> "PlanService":
        if self._plan_service is None:
            from services.billing_entitlements.plan_service import PlanService

            self._plan_service = PlanService(self.plan_config_repo)
        return self._plan_service

    @property
    def usage_service(self) -> "UsageService":
        if self._usage_service is None:
            from services.billing_entitlements.usage_service import UsageService

            self._usage_service = UsageService(
                self.usage_event_repo,
                self.usage_summary_repo,
                self.plan_service,
            )
        return self._usage_service

    @property
    def rate_limit_service(self) -> "RateLimitService":
        if self._rate_limit_service is None:
            from services.billing_entitlements.rate_limit_service import RateLimitService

            self._rate_limit_service = RateLimitService(
                repo=self.rate_limit_repo,
                plan_service=self.plan_service,
            )
        return self._rate_limit_service

    @property
    def resource_counter_service(self) -> "BillingResourceCounterService":
        if self._resource_counter_service is None:
            from services.billing_entitlements.resource_counter_service import BillingResourceCounterService

            self._resource_counter_service = BillingResourceCounterService(self.resource_count_repo)
        return self._resource_counter_service

    @property
    def capacity_enforcement_service(self) -> "CapacityEnforcementService":
        if self._capacity_enforcement_service is None:
            from services.billing_entitlements.capacity_service import CapacityEnforcementService
            from services.knowledge_base.capacity import KnowledgeBaseCapacityHandler
            from services.tools.capacity import CustomToolCapacityHandler
            from services.verticals.dispatch.capacity import build_vertical_capacity_handlers

            self._capacity_enforcement_service = CapacityEnforcementService(
                handlers=[
                    *build_vertical_capacity_handlers(self._root),
                    KnowledgeBaseCapacityHandler(
                        self._root.knowledge_base.knowledge_base_repo,
                        self.resource_counter_service,
                    ),
                    CustomToolCapacityHandler(
                        self._root.tools.custom_tool_repo,
                        self.resource_counter_service,
                    ),
                ]
            )
        return self._capacity_enforcement_service

    @property
    def entitlement_service(self) -> "EntitlementService":
        if self._entitlement_service is None:
            from services.billing_entitlements.entitlement_service import EntitlementService

            self._entitlement_service = EntitlementService(
                plan_service=self.plan_service,
                usage_service=self.usage_service,
                resource_count_repo=self.resource_count_repo,
                capacity_enforcement_service=self.capacity_enforcement_service,
                subscription_repo=self.subscription_repo,
                grant_repo=self.access_grant_repo,
                business_repo=self._root.business_profile.business_repo,
                context_engine_adapter=self._root.context_engine_adapter,
                mcp_server_adapter=self._root.mcp_server_adapter,
            )
        return self._entitlement_service

    @property
    def subscription_service(self) -> "SubscriptionService":
        if self._subscription_service is None:
            from services.billing_entitlements.subscription_service import SubscriptionService

            self._subscription_service = SubscriptionService(
                subscription_repo=self.subscription_repo,
                grant_repo=self.access_grant_repo,
                resource_count_repo=self.resource_count_repo,
                capacity_enforcement_service=self.capacity_enforcement_service,
                plan_service=self.plan_service,
                context_engine_adapter=self._root.context_engine_adapter,
                mcp_server_adapter=self._root.mcp_server_adapter,
            )
        return self._subscription_service

    @property
    def payment_service(self) -> "PaymentService":
        if self._payment_service is None:
            from services.billing_entitlements.payment_service import PaymentService

            self._payment_service = PaymentService(
                plan_service=self.plan_service,
                subscription_service=self.subscription_service,
                checkout_repo=self.checkout_intent_repo,
                payment_repo=self.payment_record_repo,
                billing_profile_repo=self.billing_profile_repo,
                enterprise_inquiry_repo=self.enterprise_inquiry_repo,
                invoice_repo=self.invoice_record_repo,
                webhook_repo=self.webhook_event_repo,
                plan_change_request_repo=self.plan_change_request_repo,
                provider_adapter=self._root.razorpay_adapter,
                settings=self._root.settings,
            )
        return self._payment_service


# Compatibility name while the package path remains `billing_entitlements`.
BillingEntitlementsContainer = BillingEntitlementsContainer
