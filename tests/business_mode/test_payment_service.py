import json
from datetime import datetime, timedelta, timezone

import pytest

from api.v1.business_mode.billing_models import CheckoutIntentStatus
from api.v1.business_mode.payment_adapters import FakeRazorpayAdapter
from api.v1.business_mode.payment_service import PaymentService
from api.v1.business_mode.plan_service import PlanService
from api.v1.business_mode.subscription_service import SubscriptionService
from config.settings import Settings

from .fakes import FakeGrantRepo, FakeSubscriptionRepo, FakeUsageRepo


class FakeCheckoutRepo:
    def __init__(self):
        self.intents = []

    def find_open_by_key(self, idempotency_key, *, is_test, now):
        return next(
            (
                intent for intent in self.intents
                if intent["idempotency_key"] == idempotency_key
                and intent["is_test"] == is_test
                and intent["status"] in {"created", "opened"}
                and intent["expires_at"] > now
            ),
            None,
        )

    def find_any_by_key(self, idempotency_key, *, is_test):
        return next(
            (
                intent for intent in self.intents
                if intent["idempotency_key"] == idempotency_key
                and intent["is_test"] == is_test
            ),
            None,
        )

    def find_open_for_request(self, *, business_id, plan_code, billing_cycle, is_test, now):
        return next(
            (
                intent for intent in reversed(self.intents)
                if intent["business_id"] == business_id
                and intent["plan_code"] == plan_code
                and intent["billing_cycle"] == billing_cycle
                and intent["is_test"] == is_test
                and intent["status"] in {"created", "opened"}
                and intent["expires_at"] > now
            ),
            None,
        )

    def create(self, intent):
        self.intents.append(dict(intent))
        return intent

    def find_by_provider_order(self, provider_order_id, *, is_test):
        return next(
            (
                intent for intent in self.intents
                if intent.get("provider_order_id") == provider_order_id and intent["is_test"] == is_test
            ),
            None,
        )

    def mark_status(self, checkout_intent_id, status, fields=None):
        for intent in self.intents:
            if intent["checkout_intent_id"] == checkout_intent_id:
                intent.update(fields or {})
                intent["status"] = status
                return dict(intent)
        return None


class FakePaymentRepo:
    def __init__(self):
        self.records = {}

    def upsert_by_provider_payment(self, provider_payment_id, fields):
        existing = self.records.get(provider_payment_id, {})
        payment_id = existing.get("payment_id") or fields.get("payment_id")
        record = {**existing, **fields, "payment_id": payment_id, "provider_payment_id": provider_payment_id}
        self.records[provider_payment_id] = record
        return dict(record)

    def list_by_business(self, business_id, *, limit=50):
        return [record for record in self.records.values() if record["business_id"] == business_id][:limit]


class FakeBillingProfileRepo:
    def __init__(self):
        self.profile = None

    def find_by_business(self, business_id):
        return dict(self.profile) if self.profile and self.profile["business_id"] == business_id else None

    def upsert(self, business_id, fields):
        self.profile = {**fields, "business_id": business_id}
        return dict(self.profile)


class FakeInvoiceRepo:
    def __init__(self):
        self.invoices = []

    def create(self, invoice):
        if any(existing["payment_id"] == invoice["payment_id"] for existing in self.invoices):
            return next(existing for existing in self.invoices if existing["payment_id"] == invoice["payment_id"])
        self.invoices.append(dict(invoice))
        return invoice

    def list_by_business(self, business_id, *, limit=50):
        return [invoice for invoice in self.invoices if invoice["business_id"] == business_id][:limit]


class FakeWebhookRepo:
    def __init__(self):
        self.events = {}

    def insert_received(self, event):
        key = (event["provider_event_id"], event["is_test"])
        if key in self.events:
            return dict(self.events[key]), False
        self.events[key] = dict(event)
        return dict(event), True

    def mark_processed(self, provider_event_id, *, is_test, duration_ms=None):
        event = self.events[(provider_event_id, is_test)]
        event["status"] = "processed"
        event["duration_ms"] = duration_ms
        return dict(event)

    def mark_failed(self, provider_event_id, *, is_test, error, duration_ms=None):
        event = self.events[(provider_event_id, is_test)]
        event["status"] = "failed"
        event["error_details"] = error
        event["duration_ms"] = duration_ms
        return dict(event)


def make_service():
    plan_service = PlanService()
    subscription_repo = FakeSubscriptionRepo()
    usage_repo = FakeUsageRepo()
    subscription_service = SubscriptionService(
        subscription_repo=subscription_repo,
        grant_repo=FakeGrantRepo(),
        usage_repo=usage_repo,
        plan_service=plan_service,
    )
    settings = Settings(
        razorpay_test_mode=True,
        payment_checkout_idempotency_minutes=30,
        payment_order_expiry_minutes=30,
    )
    checkout_repo = FakeCheckoutRepo()
    payment_repo = FakePaymentRepo()
    invoice_repo = FakeInvoiceRepo()
    webhook_repo = FakeWebhookRepo()
    service = PaymentService(
        plan_service=plan_service,
        subscription_service=subscription_service,
        checkout_repo=checkout_repo,
        payment_repo=payment_repo,
        billing_profile_repo=FakeBillingProfileRepo(),
        invoice_repo=invoice_repo,
        webhook_repo=webhook_repo,
        provider_adapter=FakeRazorpayAdapter(is_test_mode=True),
        settings=settings,
    )
    return service, subscription_repo, checkout_repo, payment_repo, invoice_repo, webhook_repo


def test_create_annual_checkout_is_idempotent_within_window():
    service, _, checkout_repo, _, _, _ = make_service()

    first = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="professional",
        billing_cycle="annual",
    )
    second = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="professional",
        billing_cycle="annual",
    )

    assert first.checkout_intent_id == second.checkout_intent_id
    assert len(checkout_repo.intents) == 1


def test_expired_checkout_key_creates_fresh_order_without_duplicate_key():
    service, _, checkout_repo, _, _, _ = make_service()
    first = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="starter",
        billing_cycle="annual",
    )
    checkout_repo.intents[0]["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)

    second = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="starter",
        billing_cycle="annual",
    )

    assert second.checkout_intent_id != first.checkout_intent_id
    assert second.provider_order_id != first.provider_order_id
    assert second.idempotency_key != first.idempotency_key
    assert len(checkout_repo.intents) == 2


def test_failed_first_checkout_does_not_mutate_subscription():
    service, subscription_repo, checkout_repo, payment_repo, _, webhook_repo = make_service()
    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="starter",
        billing_cycle="annual",
    )
    body = webhook_payload(
        event_id="evt_failed_1",
        event="payment.failed",
        order_id=checkout.provider_order_id,
        payment_id="pay_failed_1",
    )

    result = service.process_webhook(raw_body=body, signature="fake")

    assert result["status"] == "processed"
    assert subscription_repo.doc is None
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.FAILED.value
    assert payment_repo.records["pay_failed_1"]["status"] == "failed"
    assert webhook_repo.events[("evt_failed_1", True)]["duration_ms"] >= 0


def test_payment_captured_activates_subscription_and_invoice():
    service, subscription_repo, checkout_repo, payment_repo, invoice_repo, webhook_repo = make_service()
    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="professional",
        billing_cycle="annual",
    )
    body = webhook_payload(
        event_id="evt_capture_1",
        event="payment.captured",
        order_id=checkout.provider_order_id,
        payment_id="pay_capture_1",
        amount=checkout.amount_inr * 100,
    )

    result = service.process_webhook(raw_body=body, signature="fake")
    duplicate = service.process_webhook(raw_body=body, signature="fake")
    replay_with_new_event = service.process_webhook(
        raw_body=webhook_payload(
            event_id="evt_capture_2",
            event="subscription.charged",
            order_id=checkout.provider_order_id,
            payment_id="pay_capture_1",
            amount=checkout.amount_inr * 100,
        ),
        signature="fake",
    )

    assert result["handled"] is True
    assert duplicate["status"] == "duplicate"
    assert replay_with_new_event["handled"] is True
    assert subscription_repo.doc["plan_code"] == "professional"
    assert subscription_repo.doc["status"] == "active"
    assert subscription_repo.doc["provider_payment_id"] == "pay_capture_1"
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.CAPTURED.value
    assert payment_repo.records["pay_capture_1"]["status"] == "captured"
    assert len(invoice_repo.invoices) == 1
    assert invoice_repo.invoices[0]["tax_amount_inr"] is None
    assert invoice_repo.invoices[0]["tax_breakdown"] is None
    assert webhook_repo.events[("evt_capture_1", True)]["duration_ms"] >= 0


def test_webhook_event_id_header_drives_idempotency_when_payload_has_no_id():
    service, _, checkout_repo, _, invoice_repo, webhook_repo = make_service()
    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="professional",
        billing_cycle="annual",
    )
    body = webhook_payload(
        event_id="payload_id_is_removed",
        event="payment.captured",
        order_id=checkout.provider_order_id,
        payment_id="pay_capture_header_id",
        amount=checkout.amount_inr * 100,
    )
    body_without_payload_id = body.replace(b'"id": "payload_id_is_removed", ', b"")

    first = service.process_webhook(
        raw_body=body_without_payload_id,
        signature="fake",
        provider_event_id="evt_header_1",
    )
    duplicate = service.process_webhook(
        raw_body=body_without_payload_id,
        signature="fake",
        provider_event_id="evt_header_1",
    )

    assert first["handled"] is True
    assert duplicate["status"] == "duplicate"
    assert len(invoice_repo.invoices) == 1
    assert webhook_repo.events[("evt_header_1", True)]["status"] == "processed"


def test_captured_payment_amount_mismatch_does_not_activate_subscription():
    service, subscription_repo, checkout_repo, payment_repo, invoice_repo, webhook_repo = make_service()
    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="professional",
        billing_cycle="annual",
    )
    body = webhook_payload(
        event_id="evt_capture_mismatch",
        event="payment.captured",
        order_id=checkout.provider_order_id,
        payment_id="pay_capture_mismatch",
        amount=(checkout.amount_inr - 1) * 100,
    )

    with pytest.raises(ValueError, match="amount does not match"):
        service.process_webhook(raw_body=body, signature="fake")

    assert subscription_repo.doc is None
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.CREATED.value
    assert "pay_capture_mismatch" not in payment_repo.records
    assert invoice_repo.invoices == []
    event = webhook_repo.events[("evt_capture_mismatch", True)]
    assert event["status"] == "failed"
    assert event["duration_ms"] >= 0


def webhook_payload(*, event_id, event, order_id, payment_id, amount=10000):
    payload = {
        "id": event_id,
        "event": event,
        "test_mode": True,
        "payload": {
            "payment": {
                "entity": {
                    "id": payment_id,
                    "order_id": order_id,
                    "amount": amount,
                    "currency": "INR",
                }
            }
        },
    }
    return json.dumps(payload, default=json_default).encode("utf-8")


def json_default(value):
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Unsupported value: {value!r}")
