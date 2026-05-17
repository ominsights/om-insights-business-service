"""Razorpay provider adapter for Business Mode payments."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from services.business_mode.payments.ports import (
    AnnualOrderRequest,
    MonthlySubscriptionRequest,
    PaymentProviderError,
    ProviderCapabilities,
    ProviderCheckout,
    ProviderOrderDetails,
    ProviderPaymentDetails,
    ProviderRefund,
    RefundRequest,
)
from adapters.payments.razorpay_webhooks import RazorpayWebhookMixin


class RazorpayAdapter(RazorpayWebhookMixin):
    """Razorpay Orders adapter.

    Webhook signature parsing and payload extraction reuse the base Razorpay
    implementation. Only provider calls are overridden here.
    """

    BASE_URL = "https://api.razorpay.com/v1"

    def create_annual_order(self, request: AnnualOrderRequest) -> ProviderCheckout:
        # Live money note: keep provider notes minimal and non-sensitive. The
        # browser receives checkout_options only; key_secret and webhook_secret
        # must never leave server settings.
        payload = {
            "amount": request.amount_inr * 100,
            "currency": request.currency,
            "receipt": request.receipt[:40],
            "partial_payment": False,
            "notes": request.notes,
        }
        data = self._request_json("POST", "/orders", json_payload=payload)
        provider_order_id = self._required_string(data, "id")
        return ProviderCheckout(
            provider="razorpay",
            provider_order_id=provider_order_id,
            provider_subscription_id=None,
            provider_checkout_reference=provider_order_id,
            amount_inr=request.amount_inr,
            currency=request.currency,
            expires_at=request.expires_at,
            checkout_options={
                "key": self.key_id,
                "amount": request.amount_inr * 100,
                "currency": request.currency,
                "order_id": provider_order_id,
                "name": "OmInsights",
                "description": f"{request.plan_code.title()} annual plan",
                "prefill": {},
                "theme": {"color": "#1f6f8b"},
                "test_mode": self.is_test_mode,
            },
        )

    def capabilities(
        self, provider_subscription_id: str | None = None
    ) -> ProviderCapabilities:
        del provider_subscription_id
        return ProviderCapabilities(
            annual_orders=True, monthly_subscriptions=False, refunds=False
        )

    def fetch_payment(self, provider_payment_id: str) -> ProviderPaymentDetails:
        data = self._request_json("GET", f"/payments/{provider_payment_id}")

        amount = data.get("amount")
        created_at = data.get("created_at")
        captured_at = (
            datetime.fromtimestamp(created_at, tz=timezone.utc)
            if data.get("status") == "captured" and isinstance(created_at, int)
            else None
        )
        return ProviderPaymentDetails(
            provider_payment_id=str(data.get("id") or provider_payment_id),
            provider_order_id=data.get("order_id"),
            amount_inr=int(amount / 100) if isinstance(amount, int) else None,
            currency=str(data.get("currency") or "INR"),
            status=str(data.get("status") or "unknown"),
            is_test=self.is_test_mode,
            captured_at=captured_at,
            method=data.get("method"),
            payload_metadata={
                "provider": "razorpay",
                "has_order": bool(data.get("order_id")),
                "status": data.get("status"),
            },
        )

    def fetch_order(self, provider_order_id: str) -> ProviderOrderDetails:
        data = self._request_json("GET", f"/orders/{provider_order_id}")

        amount = data.get("amount")
        amount_paid = data.get("amount_paid")
        return ProviderOrderDetails(
            provider_order_id=str(data.get("id") or provider_order_id),
            amount_inr=int(amount / 100) if isinstance(amount, int) else None,
            amount_paid_inr=(
                int(amount_paid / 100) if isinstance(amount_paid, int) else None
            ),
            currency=str(data.get("currency") or "INR"),
            status=str(data.get("status") or "unknown"),
            is_test=self.is_test_mode,
            payload_metadata={
                "provider": "razorpay",
                "attempts": data.get("attempts"),
                "status": data.get("status"),
            },
        )

    def create_monthly_subscription(
        self, request: MonthlySubscriptionRequest
    ) -> ProviderCheckout:
        raise NotImplementedError(
            "Monthly subscriptions are not enabled in the MVP adapter"
        )

    def refund_payment(self, request: RefundRequest) -> ProviderRefund:
        raise NotImplementedError("Refunds are not enabled in the MVP adapter")

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_payload: dict | None = None,
    ) -> dict:
        """Call Razorpay and return a safe dict payload or a typed provider error."""
        self._ensure_configured()
        try:
            with httpx.Client(timeout=15.0, auth=(self.key_id, self._key_secret)) as client:
                url = f"{self.BASE_URL}{path}"
                if method.upper() == "POST":
                    response = client.post(url, json=json_payload)
                elif method.upper() == "GET":
                    response = client.get(url)
                else:
                    response = client.request(method, url, json=json_payload)
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise PaymentProviderError(
                "PAYMENT_PROVIDER_BAD_RESPONSE",
                "Payment provider returned an error.",
                status_code=502,
                provider="razorpay",
            ) from exc
        except httpx.RequestError as exc:
            raise PaymentProviderError(
                "PAYMENT_PROVIDER_UNAVAILABLE",
                "Payment provider is temporarily unavailable.",
                status_code=502,
                provider="razorpay",
            ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise PaymentProviderError(
                "PAYMENT_PROVIDER_BAD_RESPONSE",
                "Payment provider returned an unreadable response.",
                status_code=502,
                provider="razorpay",
            ) from exc
        if not isinstance(data, dict):
            raise PaymentProviderError(
                "PAYMENT_PROVIDER_BAD_RESPONSE",
                "Payment provider returned an unexpected response.",
                status_code=502,
                provider="razorpay",
            )
        return data

    def _ensure_configured(self) -> None:
        """Require live provider credentials before any outbound money call."""
        if not self.key_id or not self._key_secret:
            raise PaymentProviderError(
                "PAYMENT_PROVIDER_NOT_CONFIGURED",
                "Payment provider is not configured for this environment.",
                status_code=503,
                provider="razorpay",
            )

    @staticmethod
    def _required_string(data: dict, key: str) -> str:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
        raise PaymentProviderError(
            "PAYMENT_PROVIDER_BAD_RESPONSE",
            "Payment provider returned an incomplete response.",
            status_code=502,
            provider="razorpay",
        )
