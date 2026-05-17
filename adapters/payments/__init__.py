"""Payment provider adapters.

Provider-specific transport lives here so Billing Entitlements services depend on a
small adapter contract instead of Razorpay SDK or HTTP details.

Keep payment-provider code out of billing routes and services. A new provider
should add an adapter here and preserve the Billing Entitlements service contract.
"""

from .payment_adapters import (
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
from .razorpay_adapter import RazorpayAdapter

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
    "RazorpayAdapter",
    "RefundRequest",
]
