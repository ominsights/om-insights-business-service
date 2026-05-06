"""Razorpay provider adapter for Business Mode payments."""

from __future__ import annotations

import httpx

from .payment_adapters import AnnualOrderRequest, FakeRazorpayAdapter, ProviderCapabilities, ProviderCheckout


class RazorpayAdapter(FakeRazorpayAdapter):
    """Razorpay Orders adapter.

    Webhook signature parsing and payload extraction reuse the base Razorpay
    implementation. Only provider calls are overridden here.
    """

    BASE_URL = "https://api.razorpay.com/v1"

    def create_annual_order(self, request: AnnualOrderRequest) -> ProviderCheckout:
        if not self.key_id or not self._key_secret:
            raise RuntimeError("Razorpay live credentials are not configured")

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
                raise ValueError(f"Payment provider error: {exc.response.status_code}") from exc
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
                "notes": request.notes,
                "prefill": {},
                "theme": {"color": "#1f6f8b"},
                "test_mode": self.is_test_mode,
            },
        )

    def capabilities(self, provider_subscription_id: str | None = None) -> ProviderCapabilities:
        del provider_subscription_id
        return ProviderCapabilities(annual_orders=True, monthly_subscriptions=False, refunds=False)
