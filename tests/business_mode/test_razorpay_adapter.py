from datetime import datetime, timezone

import httpx
import pytest

from adapters.payments.payment_adapters import AnnualOrderRequest, PaymentProviderError
from adapters.payments.razorpay_adapter import RazorpayAdapter


def test_razorpay_adapter_sanitizes_http_status_errors(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def post(self, url, json):
            request = httpx.Request("POST", url)
            return httpx.Response(
                500, request=request, text='{"error":"provider-secret-detail"}'
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)
    adapter = RazorpayAdapter(
        key_id="rzp_test_key",
        key_secret="secret",
        webhook_secret="webhook",
        is_test_mode=True,
    )

    with pytest.raises(PaymentProviderError) as exc:
        adapter.create_annual_order(
            AnnualOrderRequest(
                business_id="biz_1",
                user_id="user_1",
                plan_code="professional",
                amount_inr=8999,
                currency="INR",
                receipt="receipt_1",
                expires_at=datetime.now(timezone.utc),
            )
        )

    assert str(exc.value) == "Payment provider returned an error."
    assert exc.value.code == "PAYMENT_PROVIDER_BAD_RESPONSE"
    assert exc.value.status_code == 502
    assert "provider-secret-detail" not in str(exc.value)


def test_razorpay_adapter_sanitizes_request_errors(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def post(self, url, json):
            request = httpx.Request("POST", url)
            raise httpx.ConnectError("low-level network detail", request=request)

    monkeypatch.setattr(httpx, "Client", FakeClient)
    adapter = RazorpayAdapter(
        key_id="rzp_test_key",
        key_secret="secret",
        webhook_secret="webhook",
        is_test_mode=True,
    )

    with pytest.raises(PaymentProviderError) as exc:
        adapter.create_annual_order(
            AnnualOrderRequest(
                business_id="biz_1",
                user_id="user_1",
                plan_code="professional",
                amount_inr=8999,
                currency="INR",
                receipt="receipt_1",
                expires_at=datetime.now(timezone.utc),
            )
        )

    assert str(exc.value) == "Payment provider is temporarily unavailable."
    assert exc.value.code == "PAYMENT_PROVIDER_UNAVAILABLE"
    assert exc.value.status_code == 502
    assert "low-level network detail" not in str(exc.value)


def test_razorpay_adapter_disables_partial_payments_explicitly(monkeypatch):
    captured_payload = {}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def post(self, url, json):
            captured_payload.update(json)
            request = httpx.Request("POST", url)
            return httpx.Response(200, request=request, json={"id": "order_test_123"})

    monkeypatch.setattr(httpx, "Client", FakeClient)
    adapter = RazorpayAdapter(
        key_id="rzp_test_key",
        key_secret="secret",
        webhook_secret="webhook",
        is_test_mode=True,
    )

    adapter.create_annual_order(
        AnnualOrderRequest(
            business_id="biz_1",
            user_id="user_1",
            plan_code="professional",
            amount_inr=8999,
            currency="INR",
            receipt="receipt_1",
            expires_at=datetime.now(timezone.utc),
        )
    )

    assert captured_payload["partial_payment"] is False


def test_razorpay_adapter_fetch_payment_returns_typed_payment_details(monkeypatch):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def get(self, url):
            request = httpx.Request("GET", url)
            return httpx.Response(
                200,
                request=request,
                json={
                    "id": "pay_test_123",
                    "order_id": "order_test_123",
                    "amount": 2499900,
                    "currency": "INR",
                    "status": "captured",
                    "method": "netbanking",
                    "created_at": 1778178885,
                },
            )

    monkeypatch.setattr(httpx, "Client", FakeClient)
    adapter = RazorpayAdapter(
        key_id="rzp_test_key",
        key_secret="secret",
        webhook_secret="webhook",
        is_test_mode=True,
    )

    payment = adapter.fetch_payment("pay_test_123")

    assert payment.provider_payment_id == "pay_test_123"
    assert payment.provider_order_id == "order_test_123"
    assert payment.amount_inr == 24999
    assert payment.currency == "INR"
    assert payment.status == "captured"
    assert payment.method == "netbanking"
