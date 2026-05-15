import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest

from adapters.payments.payment_adapters import ProviderCheckout
from config.settings import Settings
from models.business_mode.billing_models import CheckoutIntentStatus
from services.business_mode.payment_service import PaymentService
from services.business_mode.plan_service import PlanService
from services.business_mode.subscription_service import SubscriptionService

from .fakes import (
    FakeGrantRepo,
    FakeSubscriptionRepo,
    FakeUsageRepo,
    UnitRazorpayAdapter,
)

WEBHOOK_SECRET = "unit_test_webhook_secret"


def webhook_signature(body: bytes) -> str:
    return hmac.new(WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()


def checkout_signature(
    order_id: str, payment_id: str, secret: str = "unit_key_secret"
) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class FakeCheckoutRepo:
    def __init__(self):
        self.intents = []

    def find_open_by_key(self, idempotency_key, *, is_test, now):
        return next(
            (
                intent
                for intent in self.intents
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
                intent
                for intent in self.intents
                if intent["idempotency_key"] == idempotency_key
                and intent["is_test"] == is_test
            ),
            None,
        )

    def find_open_for_request(
        self, *, business_id, plan_code, billing_cycle, is_test, now
    ):
        return next(
            (
                intent
                for intent in reversed(self.intents)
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
                intent
                for intent in self.intents
                if intent.get("provider_order_id") == provider_order_id
                and intent["is_test"] == is_test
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
        record = {
            **existing,
            **fields,
            "payment_id": payment_id,
            "provider_payment_id": provider_payment_id,
        }
        self.records[provider_payment_id] = record
        return dict(record)

    def find_by_provider_payment(self, provider_payment_id, *, is_test):
        record = self.records.get(provider_payment_id)
        if record and record["is_test"] == is_test:
            return dict(record)
        return None

    def list_by_business(self, business_id, *, limit=50):
        return [
            record
            for record in self.records.values()
            if record["business_id"] == business_id
        ][:limit]


class FakeBillingProfileRepo:
    def __init__(self):
        self.profile = None

    def find_by_business(self, business_id):
        return (
            dict(self.profile)
            if self.profile and self.profile["business_id"] == business_id
            else None
        )

    def upsert(self, business_id, fields):
        self.profile = {**fields, "business_id": business_id}
        return dict(self.profile)


class FakeEnterpriseInquiryRepo:
    def __init__(self):
        self.inquiries = []

    def create(self, inquiry):
        self.inquiries.append(dict(inquiry))
        return inquiry


class FakeInvoiceRepo:
    def __init__(self):
        self.invoices = []

    def create(self, invoice):
        if any(
            existing["payment_id"] == invoice["payment_id"]
            for existing in self.invoices
        ):
            return next(
                existing
                for existing in self.invoices
                if existing["payment_id"] == invoice["payment_id"]
            )
        self.invoices.append(dict(invoice))
        return invoice

    def list_by_business(self, business_id, *, limit=50):
        return [
            invoice
            for invoice in self.invoices
            if invoice["business_id"] == business_id
        ][:limit]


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


class FakePlanChangeRequestRepo:
    def __init__(self):
        self.requests = []

    def find_pending_downgrade(self, business_id):
        for request in reversed(self.requests):
            if (
                request["business_id"] == business_id
                and request["request_type"] == "downgrade"
                and request["status"] == "pending"
            ):
                return dict(request)
        return None

    def create(self, request):
        self.requests.append(dict(request))
        return request

    def supersede_pending_downgrades(self, business_id, *, superseded_by=None):
        count = 0
        for request in self.requests:
            if (
                request["business_id"] == business_id
                and request["request_type"] == "downgrade"
                and request["status"] == "pending"
            ):
                request["status"] = "superseded"
                request["note"] = (
                    f"Superseded by {superseded_by}"
                    if superseded_by
                    else "Superseded by newer request"
                )
                count += 1
        return count


class StaticProviderAdapter(UnitRazorpayAdapter):
    def __init__(self):
        super().__init__(
            key_id="rzp_test_real",
            key_secret="unit_key_secret",
            webhook_secret=WEBHOOK_SECRET,
            is_test_mode=True,
        )
        self.created = 0

    def create_annual_order(self, request):
        self.created += 1
        self.orders[f"order_real_{self.created}"] = {
            "amount_inr": request.amount_inr,
            "amount_paid_inr": 0,
            "currency": request.currency,
            "expires_at": request.expires_at,
            "status": "created",
        }
        return ProviderCheckout(
            provider="razorpay",
            provider_order_id=f"order_real_{self.created}",
            provider_subscription_id=None,
            provider_checkout_reference=f"order_real_{self.created}",
            amount_inr=request.amount_inr,
            currency=request.currency,
            expires_at=request.expires_at,
            checkout_options={
                "key": "rzp_test_real",
                "amount": request.amount_inr * 100,
                "currency": request.currency,
                "order_id": f"order_real_{self.created}",
                "test_mode": True,
            },
        )


class DisabledProfessionalCheckoutPlanService(PlanService):
    def get_plan(self, plan_code):
        plan = super().get_plan(plan_code)
        if plan.plan_code.value == "professional":
            return plan.model_copy(update={"self_serve_checkout_enabled": False})
        return plan


def make_service(*, settings=None, provider_adapter=None, plan_service=None):
    plan_service = plan_service or PlanService()
    subscription_repo = FakeSubscriptionRepo()
    usage_repo = FakeUsageRepo()
    subscription_service = SubscriptionService(
        subscription_repo=subscription_repo,
        grant_repo=FakeGrantRepo(),
        usage_repo=usage_repo,
        plan_service=plan_service,
    )
    settings = settings or Settings(
        razorpay_test_mode=True,
        razorpay_key_id="rzp_test_unit",
        razorpay_key_secret="unit_key_secret",
        payment_checkout_idempotency_minutes=30,
        payment_order_expiry_minutes=30,
    )
    checkout_repo = FakeCheckoutRepo()
    payment_repo = FakePaymentRepo()
    invoice_repo = FakeInvoiceRepo()
    webhook_repo = FakeWebhookRepo()
    plan_change_request_repo = FakePlanChangeRequestRepo()
    service = PaymentService(
        plan_service=plan_service,
        subscription_service=subscription_service,
        checkout_repo=checkout_repo,
        payment_repo=payment_repo,
        billing_profile_repo=FakeBillingProfileRepo(),
        enterprise_inquiry_repo=FakeEnterpriseInquiryRepo(),
        invoice_repo=invoice_repo,
        webhook_repo=webhook_repo,
        plan_change_request_repo=plan_change_request_repo,
        provider_adapter=provider_adapter
        or UnitRazorpayAdapter(
            key_id=settings.razorpay_key_id,
            key_secret=settings.razorpay_key_secret,
            is_test_mode=True,
            webhook_secret=WEBHOOK_SECRET,
        ),
        settings=settings,
    )
    return (
        service,
        subscription_repo,
        checkout_repo,
        payment_repo,
        invoice_repo,
        webhook_repo,
        plan_change_request_repo,
    )


def test_create_annual_checkout_is_idempotent_within_window():
    service, _, checkout_repo, _, _, _, _ = make_service()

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


def test_create_checkout_requires_plan_catalog_self_serve_flag():
    service, _, _, _, _, _, _ = make_service(
        plan_service=DisabledProfessionalCheckoutPlanService()
    )

    with pytest.raises(ValueError, match="not available for self-serve checkout"):
        service.create_checkout(
            business_id="biz_1",
            user_id="user_1",
            plan_code="professional",
            billing_cycle="annual",
            current_plan_code="starter",
        )


def test_expired_checkout_key_creates_fresh_order_without_duplicate_key():
    service, _, checkout_repo, _, _, _, _ = make_service()
    first = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="starter",
        billing_cycle="annual",
    )
    checkout_repo.intents[0]["expires_at"] = datetime.now(timezone.utc) - timedelta(
        seconds=1
    )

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


def test_paid_provider_order_is_not_reused_for_retry_checkout():
    adapter = UnitRazorpayAdapter(
        key_id="rzp_test_unit",
        key_secret="unit_key_secret",
        webhook_secret=WEBHOOK_SECRET,
        is_test_mode=True,
    )
    service, _, checkout_repo, _, _, _, _ = make_service(provider_adapter=adapter)
    first = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="chambers",
        billing_cycle="annual",
        current_plan_code="professional",
    )
    adapter.record_payment(
        provider_payment_id="pay_pre_confirm_success",
        provider_order_id=first.provider_order_id,
        amount_inr=first.amount_inr,
    )

    second = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="chambers",
        billing_cycle="annual",
        current_plan_code="professional",
    )

    assert second.checkout_intent_id != first.checkout_intent_id
    assert second.provider_order_id != first.provider_order_id
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.EXPIRED.value
    assert checkout_repo.intents[0]["expired_reason"] == "provider_order_not_reusable"


def test_open_unit_test_checkout_intent_is_not_reused_when_real_provider_key_is_configured():
    settings = Settings(
        razorpay_test_mode=True,
        razorpay_key_id="rzp_test_real",
        razorpay_key_secret="secret",
        payment_checkout_idempotency_minutes=30,
        payment_order_expiry_minutes=30,
    )
    service, _, checkout_repo, _, _, _, _ = make_service(
        settings=settings, provider_adapter=StaticProviderAdapter()
    )
    checkout_repo.intents.append(
        {
            "checkout_intent_id": "checkout_old_unit",
            "business_id": "biz_1",
            "user_id": "user_1",
            "plan_code": "starter",
            "billing_cycle": "annual",
            "idempotency_key": "old",
            "provider": "razorpay",
            "provider_order_id": "order_fake_old",
            "provider_subscription_id": None,
            "provider_checkout_reference": "order_fake_old",
            "amount_inr": 3999,
            "currency": "INR",
            "status": "created",
            "is_test": True,
            "checkout_options": {
                "key": "rzp_test_ominsights",
                "order_id": "order_fake_old",
            },
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=30),
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
    )

    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="starter",
        billing_cycle="annual",
    )

    assert checkout.provider_order_id == "order_real_1"
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.EXPIRED.value
    assert checkout_repo.intents[0]["expired_reason"] == "provider_order_not_reusable"
    assert len(checkout_repo.intents) == 2


def test_request_downgrade_records_future_plan_change_without_mutating_subscription():
    service, subscription_repo, _, _, _, _, plan_change_repo = make_service()
    period_end = datetime.now(timezone.utc) + timedelta(days=45)
    subscription_repo.doc = {
        "business_id": "biz_1",
        "plan_code": "professional",
        "status": "active",
        "period_start": datetime.now(timezone.utc) - timedelta(days=300),
        "period_end": period_end,
        "created_at": datetime.now(timezone.utc) - timedelta(days=300),
        "updated_at": datetime.now(timezone.utc),
    }

    request = service.request_downgrade(
        business_id="biz_1",
        user_id="user_1",
        current_plan_code="professional",
        target_plan_code="starter",
    )
    duplicate = service.request_downgrade(
        business_id="biz_1",
        user_id="user_1",
        current_plan_code="professional",
        target_plan_code="starter",
    )

    assert request.status.value == "pending"
    assert request.target_plan_code.value == "starter"
    assert request.effective_at == period_end
    assert duplicate.plan_change_request_id == request.plan_change_request_id
    assert len(plan_change_repo.requests) == 1
    assert subscription_repo.doc["plan_code"] == "professional"
    assert subscription_repo.doc["status"] == "active"


def test_cancel_paid_renewal_to_free_records_plan_change_without_mutating_subscription():
    service, subscription_repo, _, _, _, _, plan_change_repo = make_service()
    period_end = datetime.now(timezone.utc) + timedelta(days=12)
    subscription_repo.doc = {
        "business_id": "biz_1",
        "plan_code": "professional",
        "status": "active",
        "period_start": datetime.now(timezone.utc) - timedelta(days=300),
        "period_end": period_end,
        "created_at": datetime.now(timezone.utc) - timedelta(days=300),
        "updated_at": datetime.now(timezone.utc),
    }

    request = service.request_downgrade(
        business_id="biz_1",
        user_id="user_1",
        current_plan_code="professional",
        target_plan_code="free",
    )

    assert request.status.value == "pending"
    assert request.target_plan_code.value == "free"
    assert request.effective_at == period_end
    assert len(plan_change_repo.requests) == 1
    assert subscription_repo.doc["plan_code"] == "professional"
    assert subscription_repo.doc["status"] == "active"


def test_checkout_signature_confirmation_fetches_provider_payment_and_activates_subscription():
    adapter = UnitRazorpayAdapter(
        key_id="rzp_test_unit",
        key_secret="unit_key_secret",
        webhook_secret=WEBHOOK_SECRET,
        is_test_mode=True,
    )
    service, subscription_repo, checkout_repo, payment_repo, invoice_repo, _, _ = (
        make_service(provider_adapter=adapter)
    )
    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="chambers",
        billing_cycle="annual",
        current_plan_code="professional",
    )
    adapter.record_payment(
        provider_payment_id="pay_confirm_1",
        provider_order_id=checkout.provider_order_id,
        amount_inr=checkout.amount_inr,
    )

    result = service.confirm_checkout_payment(
        business_id="biz_1",
        user_id="user_1",
        provider_order_id=checkout.provider_order_id,
        provider_payment_id="pay_confirm_1",
        provider_signature=checkout_signature(
            checkout.provider_order_id, "pay_confirm_1"
        ),
    )
    period_end = subscription_repo.doc["period_end"]
    webhook_body = webhook_payload(
        event_id="evt_confirm_replay_1",
        event="payment.captured",
        order_id=checkout.provider_order_id,
        payment_id="pay_confirm_1",
        amount=checkout.amount_inr * 100,
    )
    replay = service.process_webhook(
        raw_body=webhook_body, signature=webhook_signature(webhook_body)
    )

    assert result["status"] == "confirmed"
    assert result["handled"] is True
    assert replay["idempotent"] is True
    assert subscription_repo.doc["plan_code"] == "chambers"
    assert subscription_repo.doc["status"] == "active"
    assert subscription_repo.doc["provider_payment_id"] == "pay_confirm_1"
    assert subscription_repo.doc["period_end"] == period_end
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.CAPTURED.value
    assert (
        payment_repo.records["pay_confirm_1"]["metadata"]["confirmation_source"]
        == "checkout_signature_and_provider_fetch"
    )
    assert len(invoice_repo.invoices) == 1


def test_checkout_confirmation_rejects_bad_signature_without_activation():
    adapter = UnitRazorpayAdapter(
        key_secret="unit_key_secret", webhook_secret=WEBHOOK_SECRET, is_test_mode=True
    )
    service, subscription_repo, checkout_repo, payment_repo, invoice_repo, _, _ = (
        make_service(provider_adapter=adapter)
    )
    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="starter",
        billing_cycle="annual",
    )
    adapter.record_payment(
        provider_payment_id="pay_confirm_bad_sig",
        provider_order_id=checkout.provider_order_id,
        amount_inr=checkout.amount_inr,
    )

    with pytest.raises(ValueError, match="Invalid Razorpay checkout signature"):
        service.confirm_checkout_payment(
            business_id="biz_1",
            user_id="user_1",
            provider_order_id=checkout.provider_order_id,
            provider_payment_id="pay_confirm_bad_sig",
            provider_signature="not-valid",
        )

    assert subscription_repo.doc is None
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.CREATED.value
    assert payment_repo.records == {}
    assert invoice_repo.invoices == []


def test_checkout_confirmation_rejects_provider_amount_mismatch_without_activation():
    adapter = UnitRazorpayAdapter(
        key_secret="unit_key_secret", webhook_secret=WEBHOOK_SECRET, is_test_mode=True
    )
    service, subscription_repo, checkout_repo, payment_repo, invoice_repo, _, _ = (
        make_service(provider_adapter=adapter)
    )
    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="professional",
        billing_cycle="annual",
    )
    adapter.record_payment(
        provider_payment_id="pay_confirm_mismatch",
        provider_order_id=checkout.provider_order_id,
        amount_inr=checkout.amount_inr - 1,
    )

    with pytest.raises(ValueError, match="amount does not match"):
        service.confirm_checkout_payment(
            business_id="biz_1",
            user_id="user_1",
            provider_order_id=checkout.provider_order_id,
            provider_payment_id="pay_confirm_mismatch",
            provider_signature=checkout_signature(
                checkout.provider_order_id, "pay_confirm_mismatch"
            ),
        )

    assert subscription_repo.doc is None
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.CREATED.value
    assert payment_repo.records == {}
    assert invoice_repo.invoices == []


def test_new_downgrade_request_supersedes_previous_pending_target():
    service, _, _, _, _, _, plan_change_repo = make_service()

    first = service.request_downgrade(
        business_id="biz_1",
        user_id="user_1",
        current_plan_code="chambers",
        target_plan_code="professional",
    )
    second = service.request_downgrade(
        business_id="biz_1",
        user_id="user_1",
        current_plan_code="chambers",
        target_plan_code="starter",
    )

    assert first.plan_change_request_id != second.plan_change_request_id
    assert plan_change_repo.requests[0]["status"] == "superseded"
    assert plan_change_repo.requests[1]["status"] == "pending"


def test_failed_first_checkout_does_not_mutate_subscription():
    service, subscription_repo, checkout_repo, payment_repo, _, webhook_repo, _ = (
        make_service()
    )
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

    result = service.process_webhook(raw_body=body, signature=webhook_signature(body))

    assert result["status"] == "processed"
    assert subscription_repo.doc is None
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.FAILED.value
    assert payment_repo.records["pay_failed_1"]["status"] == "failed"
    assert webhook_repo.events[("evt_failed_1", True)]["duration_ms"] >= 0


def test_payment_captured_activates_subscription_and_invoice():
    (
        service,
        subscription_repo,
        checkout_repo,
        payment_repo,
        invoice_repo,
        webhook_repo,
        _,
    ) = make_service()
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

    result = service.process_webhook(raw_body=body, signature=webhook_signature(body))
    duplicate = service.process_webhook(
        raw_body=body, signature=webhook_signature(body)
    )
    period_end = subscription_repo.doc["period_end"]
    replay_body = webhook_payload(
        event_id="evt_capture_2",
        event="subscription.charged",
        order_id=checkout.provider_order_id,
        payment_id="pay_capture_1",
        amount=checkout.amount_inr * 100,
    )
    replay_with_new_event = service.process_webhook(
        raw_body=replay_body,
        signature=webhook_signature(replay_body),
    )

    assert result["handled"] is True
    assert duplicate["status"] == "duplicate"
    assert replay_with_new_event["handled"] is True
    assert replay_with_new_event["idempotent"] is True
    assert subscription_repo.doc["plan_code"] == "professional"
    assert subscription_repo.doc["status"] == "active"
    assert subscription_repo.doc["provider_payment_id"] == "pay_capture_1"
    assert subscription_repo.doc["period_end"] == period_end
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.CAPTURED.value
    assert payment_repo.records["pay_capture_1"]["status"] == "captured"
    assert len(invoice_repo.invoices) == 1
    assert invoice_repo.invoices[0]["tax_amount_inr"] is None
    assert invoice_repo.invoices[0]["tax_breakdown"] is None
    assert webhook_repo.events[("evt_capture_1", True)]["duration_ms"] >= 0


def test_late_failed_webhook_does_not_overwrite_captured_checkout():
    service, subscription_repo, checkout_repo, payment_repo, invoice_repo, _, _ = (
        make_service()
    )
    checkout = service.create_checkout(
        business_id="biz_1",
        user_id="user_1",
        plan_code="professional",
        billing_cycle="annual",
    )
    capture_body = webhook_payload(
        event_id="evt_capture_then_failed",
        event="payment.captured",
        order_id=checkout.provider_order_id,
        payment_id="pay_capture_then_failed",
        amount=checkout.amount_inr * 100,
    )
    failed_body = webhook_payload(
        event_id="evt_failed_after_capture",
        event="payment.failed",
        order_id=checkout.provider_order_id,
        payment_id="pay_failed_after_capture",
        amount=checkout.amount_inr * 100,
    )

    captured = service.process_webhook(
        raw_body=capture_body, signature=webhook_signature(capture_body)
    )
    failed = service.process_webhook(
        raw_body=failed_body, signature=webhook_signature(failed_body)
    )

    assert captured["handled"] is True
    assert failed["handled"] is True
    assert failed["reason"] == "checkout_already_captured"
    assert subscription_repo.doc["status"] == "active"
    assert subscription_repo.doc["provider_payment_id"] == "pay_capture_then_failed"
    assert checkout_repo.intents[0]["status"] == CheckoutIntentStatus.CAPTURED.value
    assert payment_repo.records["pay_capture_then_failed"]["status"] == "captured"
    assert payment_repo.records["pay_failed_after_capture"]["status"] == "failed"
    assert len(invoice_repo.invoices) == 1


def test_webhook_event_id_header_drives_idempotency_when_payload_has_no_id():
    service, _, checkout_repo, _, invoice_repo, webhook_repo, _ = make_service()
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
        signature=webhook_signature(body_without_payload_id),
        provider_event_id="evt_header_1",
    )
    duplicate = service.process_webhook(
        raw_body=body_without_payload_id,
        signature=webhook_signature(body_without_payload_id),
        provider_event_id="evt_header_1",
    )

    assert first["handled"] is True
    assert duplicate["status"] == "duplicate"
    assert len(invoice_repo.invoices) == 1
    assert webhook_repo.events[("evt_header_1", True)]["status"] == "processed"


def test_captured_payment_amount_mismatch_does_not_activate_subscription():
    (
        service,
        subscription_repo,
        checkout_repo,
        payment_repo,
        invoice_repo,
        webhook_repo,
        _,
    ) = make_service()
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
        service.process_webhook(raw_body=body, signature=webhook_signature(body))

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
