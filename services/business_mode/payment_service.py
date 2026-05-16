"""Route-facing Business Mode payment service facade."""

from __future__ import annotations

from adapters.payments.payment_adapters import PaymentProviderAdapter
from config.settings import Settings
from repositories.business_mode.billing_repositories import (
    BillingProfileRepository,
    CheckoutIntentRepository,
    EnterpriseInquiryRepository,
    InvoiceRecordRepository,
    PaymentRecordRepository,
    PlanChangeRequestRepository,
    WebhookEventRepository,
)
from services.business_mode.payments.activation import PaymentActivationMixin
from services.business_mode.payments.billing_profile import PaymentBillingProfileMixin
from services.business_mode.payments.checkout import PaymentCheckoutMixin
from services.business_mode.payments.webhooks import PaymentWebhooksMixin
from services.business_mode.plan_service import PlanService
from services.business_mode.subscription_service import SubscriptionService


class PaymentService(
    PaymentCheckoutMixin,
    PaymentWebhooksMixin,
    PaymentActivationMixin,
    PaymentBillingProfileMixin,
):
    """Creates checkouts and reconciles provider events into subscription state."""

    def __init__(
        self,
        *,
        plan_service: PlanService,
        subscription_service: SubscriptionService,
        checkout_repo: CheckoutIntentRepository,
        payment_repo: PaymentRecordRepository,
        billing_profile_repo: BillingProfileRepository,
        enterprise_inquiry_repo: EnterpriseInquiryRepository,
        invoice_repo: InvoiceRecordRepository,
        webhook_repo: WebhookEventRepository,
        plan_change_request_repo: PlanChangeRequestRepository,
        provider_adapter: PaymentProviderAdapter,
        settings: Settings,
    ):
        self._plan_service = plan_service
        self._subscription_service = subscription_service
        self._checkout_repo = checkout_repo
        self._payment_repo = payment_repo
        self._billing_profile_repo = billing_profile_repo
        self._enterprise_inquiry_repo = enterprise_inquiry_repo
        self._invoice_repo = invoice_repo
        self._webhook_repo = webhook_repo
        self._plan_change_request_repo = plan_change_request_repo
        self._adapter = provider_adapter
        self._settings = settings
