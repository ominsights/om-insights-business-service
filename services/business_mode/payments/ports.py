"""Payment provider contracts owned by Business Mode."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


class PaymentProviderError(ValueError):
    """Expected safe failure from a payment provider boundary."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 502,
        provider: str = "payment_provider",
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.provider = provider


@dataclass(frozen=True)
class AnnualOrderRequest:
    business_id: str
    user_id: str | None
    plan_code: str
    amount_inr: int
    currency: str
    receipt: str
    expires_at: datetime
    notes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MonthlySubscriptionRequest:
    business_id: str
    user_id: str | None
    plan_code: str
    amount_inr: int
    currency: str
    notes: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderCheckout:
    provider: str
    provider_order_id: str | None
    provider_subscription_id: str | None
    provider_checkout_reference: str | None
    amount_inr: int
    currency: str
    expires_at: datetime
    checkout_options: dict[str, Any]


@dataclass(frozen=True)
class ProviderWebhookEvent:
    provider_event_id: str
    event_type: str
    is_test: bool
    provider_payment_id: str | None = None
    provider_order_id: str | None = None
    provider_subscription_id: str | None = None
    amount_inr: int | None = None
    currency: str = "INR"
    captured_at: datetime | None = None
    failure_code: str | None = None
    failure_reason: str | None = None
    payload_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderPaymentDetails:
    provider_payment_id: str
    provider_order_id: str | None
    amount_inr: int | None
    currency: str
    status: str
    is_test: bool
    captured_at: datetime | None = None
    method: str | None = None
    payload_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderOrderDetails:
    provider_order_id: str
    amount_inr: int | None
    amount_paid_inr: int | None
    currency: str
    status: str
    is_test: bool
    payload_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderCapabilities:
    annual_orders: bool = True
    monthly_subscriptions: bool = False
    subscription_update: bool = False
    payment_method_update: bool = False
    refunds: bool = False


@dataclass(frozen=True)
class RefundRequest:
    provider_payment_id: str
    amount_inr: int
    reason: str


@dataclass(frozen=True)
class ProviderRefund:
    provider_refund_id: str
    provider_payment_id: str
    amount_inr: int
    status: str


class PaymentProviderAdapter(Protocol):
    def create_annual_order(self, request: AnnualOrderRequest) -> ProviderCheckout: ...

    def create_monthly_subscription(
        self, request: MonthlySubscriptionRequest
    ) -> ProviderCheckout: ...

    def verify_webhook_signature(
        self, raw_body: bytes, signature: str | None
    ) -> bool: ...

    def parse_webhook(self, raw_body: bytes) -> ProviderWebhookEvent: ...

    def verify_checkout_signature(
        self,
        *,
        provider_order_id: str,
        provider_payment_id: str,
        signature: str | None,
    ) -> bool: ...

    def fetch_order(self, provider_order_id: str) -> ProviderOrderDetails: ...

    def fetch_payment(self, provider_payment_id: str) -> ProviderPaymentDetails: ...

    def refund_payment(self, request: RefundRequest) -> ProviderRefund: ...

    def capabilities(
        self, provider_subscription_id: str | None = None
    ) -> ProviderCapabilities: ...
