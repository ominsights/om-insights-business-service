"""Payment provider adapter contracts and Razorpay webhook parsing."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol
from uuid import uuid4


def _now() -> datetime:
    return datetime.now(timezone.utc)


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


class _RazorpayWebhookMixin:
    """Shared Razorpay webhook parsing and HMAC verification."""

    def __init__(
        self,
        *,
        key_id: str | None = None,
        key_secret: str | None = None,
        webhook_secret: str | None = None,
        is_test_mode: bool = True,
        checkout_expiry_minutes: int = 30,
    ):
        self.key_id = key_id or ""
        self._key_secret = key_secret
        self._webhook_secret = webhook_secret
        self.is_test_mode = is_test_mode
        self.checkout_expiry_minutes = checkout_expiry_minutes

    def verify_webhook_signature(self, raw_body: bytes, signature: str | None) -> bool:
        if not signature or not self._webhook_secret:
            return False
        expected = hmac.new(
            self._webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature)

    def verify_checkout_signature(
        self,
        *,
        provider_order_id: str,
        provider_payment_id: str,
        signature: str | None,
    ) -> bool:
        if (
            not provider_order_id
            or not provider_payment_id
            or not signature
            or not self._key_secret
        ):
            return False
        message = f"{provider_order_id}|{provider_payment_id}".encode("utf-8")
        expected = hmac.new(
            self._key_secret.encode("utf-8"), message, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature)

    def parse_webhook(self, raw_body: bytes) -> ProviderWebhookEvent:
        payload = json.loads(raw_body.decode("utf-8"))
        event_type = str(payload.get("event") or payload.get("type") or "unknown")
        root = payload.get("payload") or {}
        entity_kind = next(
            (kind for kind in ("payment", "subscription", "order") if kind in root),
            None,
        )
        entity = self._entity(payload)
        order_id = entity.get("order_id") or payload.get("order_id")
        payment_id = (
            entity.get("id")
            if entity_kind == "payment" or event_type.startswith("payment.")
            else entity.get("payment_id")
        )
        subscription_id = (
            entity.get("id")
            if entity_kind == "subscription"
            else entity.get("subscription_id")
        ) or payload.get("subscription_id")
        amount = entity.get("amount")
        amount_inr = int(amount / 100) if isinstance(amount, int) else None
        created_at = entity.get("created_at")
        captured_at = (
            datetime.fromtimestamp(created_at, tz=timezone.utc)
            if event_type in {"payment.captured", "subscription.charged"}
            and isinstance(created_at, int)
            else (
                _now()
                if event_type in {"payment.captured", "subscription.charged"}
                else None
            )
        )
        return ProviderWebhookEvent(
            provider_event_id=str(payload.get("id") or f"evt_generated_{uuid4().hex}"),
            event_type=event_type,
            is_test=bool(payload.get("test_mode", self.is_test_mode)),
            provider_payment_id=payment_id,
            provider_order_id=order_id,
            provider_subscription_id=subscription_id,
            amount_inr=amount_inr,
            currency=str(entity.get("currency") or "INR"),
            captured_at=captured_at,
            failure_code=entity.get("error_code"),
            failure_reason=entity.get("error_description"),
            payload_metadata={
                "provider": "razorpay",
                "contains_payment": bool(payment_id),
                "contains_order": bool(order_id),
                "contains_subscription": bool(subscription_id),
            },
        )

    def _entity(self, payload: dict[str, Any]) -> dict[str, Any]:
        root = payload.get("payload") or {}
        if "payment" in root:
            return dict((root.get("payment") or {}).get("entity") or {})
        if "subscription" in root:
            return dict((root.get("subscription") or {}).get("entity") or {})
        if "order" in root:
            return dict((root.get("order") or {}).get("entity") or {})
        return dict(payload.get("entity") or {})
