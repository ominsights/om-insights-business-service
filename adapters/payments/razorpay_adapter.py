"""Razorpay provider adapter for Business Mode payments."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx

from adapters.payments.payment_adapters import (
    AnnualOrderRequest,
    MonthlySubscriptionRequest,
    ProviderCapabilities,
    ProviderCheckout,
    ProviderOrderDetails,
    ProviderPaymentDetails,
    ProviderRefund,
    RefundRequest,
    _RazorpayWebhookMixin,
)


class RazorpayAdapter(_RazorpayWebhookMixin):
    """Razorpay Orders adapter.

    Webhook signature parsing and payload extraction reuse the base Razorpay
    implementation. Only provider calls are overridden here.
    """

    BASE_URL = "https://api.razorpay.com/v1"

    def create_annual_order(self, request: AnnualOrderRequest) -> ProviderCheckout:
        if not self.key_id or not self._key_secret:
            raise ValueError("Razorpay credentials are not configured")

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
        with httpx.Client(timeout=15.0, auth=(self.key_id, self._key_secret)) as client:
            try:
                response = client.post(f"{self.BASE_URL}/orders", json=payload)
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise ValueError(
                    f"Payment provider error: {exc.response.status_code}"
                ) from exc
            except httpx.RequestError as exc:
                raise ValueError("Payment provider request failed") from exc
            data = response.json()

        provider_order_id = data["id"]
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
        if not self.key_id or not self._key_secret:
            raise ValueError("Razorpay credentials are not configured")

        with httpx.Client(timeout=15.0, auth=(self.key_id, self._key_secret)) as client:
            try:
                response = client.get(f"{self.BASE_URL}/payments/{provider_payment_id}")
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise ValueError(
                    f"Payment provider error: {exc.response.status_code}"
                ) from exc
            except httpx.RequestError as exc:
                raise ValueError("Payment provider request failed") from exc
            data = response.json()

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
        if not self.key_id or not self._key_secret:
            raise ValueError("Razorpay credentials are not configured")

        with httpx.Client(timeout=15.0, auth=(self.key_id, self._key_secret)) as client:
            try:
                response = client.get(f"{self.BASE_URL}/orders/{provider_order_id}")
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise ValueError(
                    f"Payment provider error: {exc.response.status_code}"
                ) from exc
            except httpx.RequestError as exc:
                raise ValueError("Payment provider request failed") from exc
            data = response.json()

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
