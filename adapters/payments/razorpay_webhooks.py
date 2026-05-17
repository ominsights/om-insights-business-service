"""Razorpay webhook parsing and signature verification.

Keep this provider-specific HMAC and payload mapping out of the generic payment
contracts module. Business Mode services depend on the provider-neutral
``PaymentProviderAdapter`` protocol; Razorpay details stay here.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from services.business_mode.payments.ports import ProviderWebhookEvent


def _now() -> datetime:
    return datetime.now(timezone.utc)


class RazorpayWebhookMixin:
    """Shared Razorpay webhook parsing and checkout HMAC verification."""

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
