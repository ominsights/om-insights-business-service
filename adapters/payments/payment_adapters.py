"""Compatibility re-exports for Billing Entitlements payment provider contracts.

The service-owned contract source is `services.billing_entitlements.payments.ports`.
Keep this module as a stable import path for adapter tests and older callers.
"""

from services.billing_entitlements.payments.ports import (
    AnnualOrderRequest,
    MonthlySubscriptionRequest,
    PaymentProviderAdapter,
    PaymentProviderError,
    ProviderCapabilities,
    ProviderCheckout,
    ProviderOrderDetails,
    ProviderPaymentDetails,
    ProviderRefund,
    ProviderWebhookEvent,
    RefundRequest,
)

__all__ = [
    "AnnualOrderRequest",
    "MonthlySubscriptionRequest",
    "PaymentProviderAdapter",
    "PaymentProviderError",
    "ProviderCapabilities",
    "ProviderCheckout",
    "ProviderOrderDetails",
    "ProviderPaymentDetails",
    "ProviderRefund",
    "ProviderWebhookEvent",
    "RefundRequest",
]
