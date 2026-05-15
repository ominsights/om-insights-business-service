import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from config.settings import Settings
from models.business_mode.billing_models import BillingCycle
from models.business_mode.enums import (
    ActionKey,
    GrantType,
    PlanCode,
    SubscriptionStatus,
)
from services.business_mode.config import PLAN_CATALOG, RATE_LIMITS
from services.business_mode.entitlement_service import EntitlementService
from services.business_mode.payment_service import PaymentService
from services.business_mode.plan_service import PlanService
from services.business_mode.rate_limit_service import RateLimitService
from services.business_mode.resource_counter_service import (
    BusinessModeResourceCounterService,
)
from services.business_mode.subscription_service import SubscriptionService
from services.business_mode.usage_service import UsageService

from .fakes import (
    FakeGrantRepo,
    FakeRateLimitRepo,
    FakeSubscriptionRepo,
    FakeUsageRepo,
    UnitRazorpayAdapter,
)

BIZ = "biz_plan_matrix"
USER = "user_plan_matrix"
NOW = datetime(2026, 5, 5, 12, 0, tzinfo=timezone.utc)
WEBHOOK_SECRET = "unit_test_webhook_secret"


def webhook_signature(body: bytes) -> str:
    return hmac.new(WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()


EXPECTED_LIMITS = {
    PlanCode.FREE: {
        "active_matters": 1,
        "ai_actions_daily": 8,
        "ai_actions_monthly": 0,
        "hearing_packets_monthly": 1,
        "linked_documents": 10,
        "storage_bytes": 500 * 1024 * 1024,
        "kb_entries": 3,
        "custom_tools": 0,
        "ai_export_monthly": 0,
        "cross_matter_memory": False,
    },
    PlanCode.STARTER: {
        "active_matters": 3,
        "ai_actions_daily": 0,
        "ai_actions_monthly": 150,
        "hearing_packets_monthly": 3,
        "linked_documents": 50,
        "storage_bytes": 2 * 1024 * 1024 * 1024,
        "kb_entries": 10,
        "custom_tools": 0,
        "ai_export_monthly": 5,
        "cross_matter_memory": False,
    },
    PlanCode.PROFESSIONAL: {
        "active_matters": 25,
        "ai_actions_daily": 0,
        "ai_actions_monthly": 750,
        "hearing_packets_monthly": 20,
        "linked_documents": 250,
        "storage_bytes": 10 * 1024 * 1024 * 1024,
        "kb_entries": 50,
        "custom_tools": 3,
        "ai_export_monthly": 50,
        "cross_matter_memory": True,
    },
    PlanCode.CHAMBERS: {
        "active_matters": 100,
        "ai_actions_daily": 0,
        "ai_actions_monthly": 2500,
        "hearing_packets_monthly": 75,
        "linked_documents": 1000,
        "storage_bytes": 30 * 1024 * 1024 * 1024,
        "kb_entries": 200,
        "custom_tools": 10,
        "ai_export_monthly": 200,
        "cross_matter_memory": True,
    },
    PlanCode.ENTERPRISE: {
        "active_matters": -1,
        "ai_actions_daily": -1,
        "ai_actions_monthly": -1,
        "hearing_packets_monthly": -1,
        "linked_documents": -1,
        "storage_bytes": -1,
        "kb_entries": -1,
        "custom_tools": -1,
        "ai_export_monthly": -1,
        "cross_matter_memory": True,
    },
}

EXPECTED_RATE_LIMITS = {
    PlanCode.FREE: {"query_per_minute": 10, "general_per_minute": 30},
    PlanCode.STARTER: {"query_per_minute": 20, "general_per_minute": 60},
    PlanCode.PROFESSIONAL: {"query_per_minute": 30, "general_per_minute": 100},
    PlanCode.CHAMBERS: {"query_per_minute": 60, "general_per_minute": 200},
    PlanCode.ENTERPRISE: {"query_per_minute": 120, "general_per_minute": 500},
}

LIMIT_ACTIONS = [
    ("active_matters", ActionKey.CREATE_LEGAL_MATTER, "active_matters"),
    ("ai_actions", ActionKey.QUERY, "ai_actions_monthly"),
    ("hearing_packets", ActionKey.GENERATE_HEARING_PACKET, "hearing_packets_monthly"),
    ("documents", ActionKey.UPLOAD_DOCUMENT, "linked_documents"),
    ("kb_entries", ActionKey.CREATE_KB_ENTRY, "kb_entries"),
    ("custom_tools", ActionKey.PUBLISH_CUSTOM_TOOL, "custom_tools"),
    ("ai_exports", ActionKey.EXPORT_MATTER_PACKET, "ai_export_monthly"),
]


@dataclass
class EntitlementStack:
    plan_service: PlanService
    usage_repo: FakeUsageRepo
    subscription_repo: FakeSubscriptionRepo
    grant_repo: FakeGrantRepo
    usage_service: UsageService
    entitlement_service: EntitlementService
    subscription_service: SubscriptionService


class FakeCheckoutRepo:
    def __init__(self):
        self.intents: list[dict[str, Any]] = []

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
        self.records: dict[str, dict[str, Any]] = {}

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
        self.requests: list[dict[str, Any]] = []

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
                count += 1
        return count


@dataclass
class PaymentStack:
    payment_service: PaymentService
    entitlement_service: EntitlementService
    subscription_repo: FakeSubscriptionRepo
    usage_repo: FakeUsageRepo
    checkout_repo: FakeCheckoutRepo


def subscription_doc(
    plan_code: PlanCode, *, status=SubscriptionStatus.ACTIVE, period_end=None
):
    return {
        "business_id": BIZ,
        "plan_code": plan_code.value,
        "status": status.value,
        "period_start": NOW - timedelta(days=1),
        "period_end": period_end or NOW + timedelta(days=30),
        "created_at": NOW - timedelta(days=1),
        "updated_at": NOW - timedelta(days=1),
    }


def grant_doc(
    plan_code: PlanCode,
    *,
    starts_at=None,
    expires_at=None,
    revoked_at=None,
    grant_type=GrantType.BETA,
):
    return {
        "business_id": BIZ,
        "grant_type": grant_type.value,
        "plan_code": plan_code.value,
        "starts_at": starts_at or NOW - timedelta(days=1),
        "expires_at": expires_at or NOW + timedelta(days=30),
        "granted_by": "qa",
        "revoked_at": revoked_at,
        "created_at": NOW - timedelta(days=1),
        "updated_at": NOW - timedelta(days=1),
    }


def make_entitlement_stack(
    *,
    plan_code: PlanCode = PlanCode.FREE,
    grants: list[dict[str, Any]] | None = None,
    subscription: dict[str, Any] | None = None,
    usage_repo: FakeUsageRepo | None = None,
) -> EntitlementStack:
    plan_service = PlanService()
    usage_repo = usage_repo or FakeUsageRepo()
    subscription_repo = FakeSubscriptionRepo(
        subscription
        if subscription is not None
        else (None if plan_code == PlanCode.FREE else subscription_doc(plan_code))
    )
    grant_repo = FakeGrantRepo(grants)
    usage_service = UsageService(usage_repo, plan_service)
    entitlement_service = EntitlementService(
        plan_service=plan_service,
        usage_service=usage_service,
        usage_repo=usage_repo,
        subscription_repo=subscription_repo,
        grant_repo=grant_repo,
    )
    subscription_service = SubscriptionService(
        subscription_repo=subscription_repo,
        grant_repo=grant_repo,
        usage_repo=usage_repo,
        plan_service=plan_service,
    )
    return EntitlementStack(
        plan_service=plan_service,
        usage_repo=usage_repo,
        subscription_repo=subscription_repo,
        grant_repo=grant_repo,
        usage_service=usage_service,
        entitlement_service=entitlement_service,
        subscription_service=subscription_service,
    )


def make_payment_stack(plan_code: PlanCode = PlanCode.FREE) -> PaymentStack:
    base = make_entitlement_stack(plan_code=plan_code)
    payment_service = PaymentService(
        plan_service=base.plan_service,
        subscription_service=base.subscription_service,
        checkout_repo=FakeCheckoutRepo(),
        payment_repo=FakePaymentRepo(),
        billing_profile_repo=FakeBillingProfileRepo(),
        enterprise_inquiry_repo=FakeEnterpriseInquiryRepo(),
        invoice_repo=FakeInvoiceRepo(),
        webhook_repo=FakeWebhookRepo(),
        plan_change_request_repo=FakePlanChangeRequestRepo(),
        provider_adapter=UnitRazorpayAdapter(
            is_test_mode=True, webhook_secret=WEBHOOK_SECRET
        ),
        settings=Settings(
            razorpay_test_mode=True,
            payment_checkout_idempotency_minutes=30,
            payment_order_expiry_minutes=30,
        ),
    )
    return PaymentStack(
        payment_service=payment_service,
        entitlement_service=base.entitlement_service,
        subscription_repo=base.subscription_repo,
        usage_repo=base.usage_repo,
        checkout_repo=payment_service._checkout_repo,
    )


def set_usage(
    stack: EntitlementStack,
    *,
    action: ActionKey,
    plan_code: PlanCode,
    limit_key: str,
    used: int,
    now: datetime = NOW,
):
    repo = stack.usage_repo
    if limit_key == "active_matters":
        repo.active_matters = used
        repo.resource_counts[(BIZ, "active_matters")] = used
        return
    if limit_key == "linked_documents":
        repo.document_count = used
        return
    if limit_key == "kb_entries":
        repo.kb_entries = used
        return
    if limit_key == "custom_tools":
        repo.custom_tools = used
        repo.resource_counts[(BIZ, "custom_tools")] = used
        return
    cycle_key = stack.usage_service.cycle_key_for(action, plan_code, now)
    repo.summaries[(BIZ, cycle_key)] = {
        "business_id": BIZ,
        "cycle_key": cycle_key,
        "counters": {action.value: used},
        "cost_units": {},
    }


def webhook_payload(*, event_id, event, order_id, payment_id, amount=10000):
    return json.dumps(
        {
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
    ).encode("utf-8")


def activate_plan_via_checkout(
    stack: PaymentStack, *, current_plan: PlanCode, target_plan: PlanCode
):
    checkout = stack.payment_service.create_checkout(
        business_id=BIZ,
        user_id=USER,
        plan_code=target_plan,
        billing_cycle=BillingCycle.ANNUAL,
        current_plan_code=current_plan,
    )
    body = webhook_payload(
        event_id=f"evt_{current_plan.value}_{target_plan.value}",
        event="payment.captured",
        order_id=checkout.provider_order_id,
        payment_id=f"pay_{current_plan.value}_{target_plan.value}",
        amount=checkout.amount_inr * 100,
    )
    stack.payment_service.process_webhook(
        raw_body=body,
        signature=webhook_signature(body),
        provider_event_id=f"evt_header_{current_plan.value}_{target_plan.value}",
    )
    return checkout


def test_plan_catalog_matches_published_matrix():
    for plan_code, expected_limits in EXPECTED_LIMITS.items():
        actual = PLAN_CATALOG[plan_code.value]["limits"]
        for key, expected in expected_limits.items():
            assert actual[key] == expected, f"{plan_code.value}.{key}"
        assert RATE_LIMITS[plan_code.value] == EXPECTED_RATE_LIMITS[plan_code]


@pytest.mark.parametrize("plan_code", list(PlanCode))
@pytest.mark.parametrize("label,action,limit_key", LIMIT_ACTIONS)
def test_plan_limit_boundaries(label, action, limit_key, plan_code):
    stack = make_entitlement_stack(plan_code=plan_code)
    expected_limit_key = (
        "ai_actions_daily"
        if plan_code == PlanCode.FREE and action == ActionKey.QUERY
        else limit_key
    )
    limit = int(EXPECTED_LIMITS[plan_code][expected_limit_key])

    if limit == -1:
        set_usage(
            stack,
            action=action,
            plan_code=plan_code,
            limit_key=limit_key,
            used=10_000,
            now=NOW,
        )
        decision = stack.entitlement_service.can_perform(
            business_id=BIZ,
            user_id=USER,
            action_key=action,
            metadata={"upload_size_bytes": 0},
            now=NOW,
        )
        assert decision.allowed is True, label
        assert decision.limit == -1
        return

    if limit > 0:
        set_usage(
            stack,
            action=action,
            plan_code=plan_code,
            limit_key=limit_key,
            used=limit - 1,
            now=NOW,
        )
        allowed = stack.entitlement_service.can_perform(
            business_id=BIZ,
            user_id=USER,
            action_key=action,
            metadata={"upload_size_bytes": 0},
            now=NOW,
        )
        assert (
            allowed.allowed is True
        ), f"{plan_code.value}.{label} should allow at limit-1"

    for used in {limit, limit + 1}:
        stack = make_entitlement_stack(plan_code=plan_code)
        set_usage(
            stack,
            action=action,
            plan_code=plan_code,
            limit_key=limit_key,
            used=used,
            now=NOW,
        )
        denied = stack.entitlement_service.can_perform(
            business_id=BIZ,
            user_id=USER,
            action_key=action,
            metadata={"upload_size_bytes": 0},
            now=NOW,
        )
        detail = denied.denial_detail()
        assert (
            denied.allowed is False
        ), f"{plan_code.value}.{label} should deny at used={used}"
        assert detail["current_plan"] == plan_code.value
        assert detail["usage"]["limit"] == limit
        assert str(limit) in detail["message"]
        assert stack.plan_service.get_plan(plan_code).display_name in detail["message"]
        if plan_code != PlanCode.ENTERPRISE:
            assert detail["recommended_plan"] is not None


def test_storage_projection_denies_before_processing_when_upload_would_exceed_plan():
    stack = make_entitlement_stack(plan_code=PlanCode.STARTER)
    limit = EXPECTED_LIMITS[PlanCode.STARTER]["storage_bytes"]
    stack.usage_repo.document_count = 1
    stack.usage_repo.storage_bytes = limit - 100

    decision = stack.entitlement_service.can_perform(
        business_id=BIZ,
        user_id=USER,
        action_key=ActionKey.UPLOAD_DOCUMENT,
        metadata={"upload_size_bytes": 101},
        now=NOW,
    )

    assert decision.allowed is False
    assert decision.cycle_key == "storage_bytes"
    assert decision.used == limit + 1
    assert decision.limit == limit


@pytest.mark.parametrize(
    "current_plan,target_plan",
    [
        (PlanCode.FREE, PlanCode.STARTER),
        (PlanCode.FREE, PlanCode.PROFESSIONAL),
        (PlanCode.FREE, PlanCode.CHAMBERS),
        (PlanCode.STARTER, PlanCode.PROFESSIONAL),
        (PlanCode.STARTER, PlanCode.CHAMBERS),
        (PlanCode.PROFESSIONAL, PlanCode.CHAMBERS),
    ],
)
def test_checkout_webhook_upgrades_effective_plan_and_limits(current_plan, target_plan):
    stack = make_payment_stack(current_plan)
    current_limit = EXPECTED_LIMITS[current_plan]["active_matters"]
    if current_limit != -1:
        stack.usage_repo.resource_counts[(BIZ, "active_matters")] = current_limit
        before = stack.entitlement_service.can_perform(
            business_id=BIZ,
            user_id=USER,
            action_key=ActionKey.CREATE_LEGAL_MATTER,
            now=NOW,
        )
        assert before.allowed is False

    activate_plan_via_checkout(
        stack, current_plan=current_plan, target_plan=target_plan
    )
    plan_code, status, subscription, _ = (
        stack.entitlement_service.resolve_effective_plan(BIZ, user_id=USER, now=NOW)
    )

    assert plan_code == target_plan
    assert status == SubscriptionStatus.ACTIVE
    assert subscription is not None
    assert subscription.plan_code == target_plan
    after = stack.entitlement_service.can_perform(
        business_id=BIZ,
        user_id=USER,
        action_key=ActionKey.CREATE_LEGAL_MATTER,
        now=NOW,
    )
    assert after.allowed is True


@pytest.mark.parametrize(
    "current_plan,allowed_targets,denied_targets",
    [
        (
            PlanCode.FREE,
            {PlanCode.STARTER, PlanCode.PROFESSIONAL, PlanCode.CHAMBERS},
            {PlanCode.FREE, PlanCode.ENTERPRISE},
        ),
        (
            PlanCode.STARTER,
            {PlanCode.PROFESSIONAL, PlanCode.CHAMBERS},
            {PlanCode.FREE, PlanCode.STARTER, PlanCode.ENTERPRISE},
        ),
        (
            PlanCode.PROFESSIONAL,
            {PlanCode.CHAMBERS},
            {
                PlanCode.FREE,
                PlanCode.STARTER,
                PlanCode.PROFESSIONAL,
                PlanCode.ENTERPRISE,
            },
        ),
        (
            PlanCode.CHAMBERS,
            set(),
            {
                PlanCode.FREE,
                PlanCode.STARTER,
                PlanCode.PROFESSIONAL,
                PlanCode.CHAMBERS,
                PlanCode.ENTERPRISE,
            },
        ),
        (
            PlanCode.ENTERPRISE,
            set(),
            {
                PlanCode.FREE,
                PlanCode.STARTER,
                PlanCode.PROFESSIONAL,
                PlanCode.CHAMBERS,
                PlanCode.ENTERPRISE,
            },
        ),
    ],
)
def test_checkout_eligibility_by_current_plan(
    current_plan, allowed_targets, denied_targets
):
    stack = make_payment_stack(current_plan)
    for target in allowed_targets:
        checkout = stack.payment_service.create_checkout(
            business_id=BIZ,
            user_id=USER,
            plan_code=target,
            billing_cycle=BillingCycle.ANNUAL,
            current_plan_code=current_plan,
        )
        assert checkout.plan_code == target

    for target in denied_targets:
        with pytest.raises(ValueError):
            stack.payment_service.create_checkout(
                business_id=f"{BIZ}_{target.value}",
                user_id=USER,
                plan_code=target,
                billing_cycle=BillingCycle.ANNUAL,
                current_plan_code=current_plan,
            )


@pytest.mark.parametrize("plan_code", list(PlanCode))
@pytest.mark.parametrize(
    "action,scope_key",
    [(ActionKey.QUERY, "query_per_minute"), ("create_checkout", "general_per_minute")],
)
def test_rate_limit_boundaries_per_plan(plan_code, action, scope_key):
    plan_service = PlanService()
    rate_service = RateLimitService(repo=FakeRateLimitRepo(), plan_service=plan_service)
    limit = EXPECTED_RATE_LIMITS[plan_code][scope_key]

    for _ in range(limit):
        decision = rate_service.check_and_increment(
            business_id=BIZ,
            user_id=USER,
            action_key=action,
            plan_code=plan_code,
            now=NOW.replace(second=10),
        )
        assert decision.allowed is True

    denied = rate_service.check_and_increment(
        business_id=BIZ,
        user_id=USER,
        action_key=action,
        plan_code=plan_code,
        now=NOW.replace(second=10),
    )
    assert denied.allowed is False
    assert denied.limit == limit
    assert denied.used == limit + 1
    assert denied.retry_after_seconds == 50


@pytest.mark.parametrize(
    "subscription,grants,expected",
    [
        (
            None,
            [grant_doc(PlanCode.PROFESSIONAL, grant_type=GrantType.BETA)],
            PlanCode.PROFESSIONAL,
        ),
        (
            subscription_doc(PlanCode.PROFESSIONAL),
            [grant_doc(PlanCode.CHAMBERS, grant_type=GrantType.FOUNDING)],
            PlanCode.CHAMBERS,
        ),
        (
            subscription_doc(PlanCode.PROFESSIONAL),
            [grant_doc(PlanCode.CHAMBERS, expires_at=NOW - timedelta(minutes=1))],
            PlanCode.PROFESSIONAL,
        ),
        (
            None,
            [grant_doc(PlanCode.PROFESSIONAL, revoked_at=NOW - timedelta(minutes=1))],
            PlanCode.FREE,
        ),
        (
            None,
            [grant_doc(PlanCode.PROFESSIONAL), grant_doc(PlanCode.CHAMBERS)],
            PlanCode.CHAMBERS,
        ),
        (
            subscription_doc(PlanCode.PROFESSIONAL),
            [grant_doc(PlanCode.STARTER)],
            PlanCode.PROFESSIONAL,
        ),
        (
            subscription_doc(PlanCode.STARTER),
            [grant_doc(PlanCode.PROFESSIONAL)],
            PlanCode.PROFESSIONAL,
        ),
        (
            subscription_doc(
                PlanCode.FREE, status=SubscriptionStatus.FREE, period_end=None
            ),
            [grant_doc(PlanCode.ENTERPRISE)],
            PlanCode.ENTERPRISE,
        ),
    ],
)
def test_best_valid_access_wins_for_grants_and_subscriptions(
    subscription, grants, expected
):
    stack = make_entitlement_stack(subscription=subscription, grants=grants)

    plan_code, _, _, grant = stack.entitlement_service.resolve_effective_plan(
        BIZ, user_id=USER, now=NOW
    )

    assert plan_code == expected
    active_grant_plans = [
        PlanCode(grant["plan_code"])
        for grant in grants
        if grant["starts_at"] <= NOW < grant["expires_at"]
        and grant.get("revoked_at") is None
    ]
    if expected in active_grant_plans:
        assert grant is not None


def test_grant_expiry_mid_session_falls_back_on_next_check():
    grant = grant_doc(PlanCode.PROFESSIONAL, expires_at=NOW + timedelta(minutes=5))
    stack = make_entitlement_stack(grants=[grant])

    before, _, _, _ = stack.entitlement_service.resolve_effective_plan(
        BIZ, user_id=USER, now=NOW
    )
    after, _, _, _ = stack.entitlement_service.resolve_effective_plan(
        BIZ,
        user_id=USER,
        now=NOW + timedelta(minutes=6),
    )

    assert before == PlanCode.PROFESSIONAL
    assert after == PlanCode.FREE


def test_daily_and_monthly_usage_cycles_reset_at_expected_boundaries():
    stack = make_entitlement_stack(plan_code=PlanCode.FREE)
    may_5 = datetime(2026, 5, 5, 23, 59, tzinfo=timezone.utc)
    may_6 = datetime(2026, 5, 6, 0, 1, tzinfo=timezone.utc)
    set_usage(
        stack,
        action=ActionKey.QUERY,
        plan_code=PlanCode.FREE,
        limit_key="ai_actions_monthly",
        used=8,
        now=may_5,
    )

    denied = stack.entitlement_service.can_perform(
        business_id=BIZ,
        action_key=ActionKey.QUERY,
        user_id=USER,
        now=may_5,
    )
    reset = stack.entitlement_service.can_perform(
        business_id=BIZ,
        action_key=ActionKey.QUERY,
        user_id=USER,
        now=may_6,
    )

    assert denied.allowed is False
    assert denied.cycle_key == "2026-05-05"
    assert reset.allowed is True
    assert reset.cycle_key == "2026-05-06"

    starter = make_entitlement_stack(plan_code=PlanCode.STARTER)
    may = datetime(2026, 5, 31, 23, 59, tzinfo=timezone.utc)
    june = datetime(2026, 6, 1, 0, 1, tzinfo=timezone.utc)
    set_usage(
        starter,
        action=ActionKey.QUERY,
        plan_code=PlanCode.STARTER,
        limit_key="ai_actions_monthly",
        used=149,
        now=may,
    )
    allowed_150 = starter.entitlement_service.can_perform(
        business_id=BIZ,
        action_key=ActionKey.QUERY,
        user_id=USER,
        now=may,
    )
    set_usage(
        starter,
        action=ActionKey.QUERY,
        plan_code=PlanCode.STARTER,
        limit_key="ai_actions_monthly",
        used=150,
        now=may,
    )
    denied_151 = starter.entitlement_service.can_perform(
        business_id=BIZ,
        action_key=ActionKey.QUERY,
        user_id=USER,
        now=may,
    )
    reset_month = starter.entitlement_service.can_perform(
        business_id=BIZ,
        action_key=ActionKey.QUERY,
        user_id=USER,
        now=june,
    )

    assert allowed_150.allowed is True
    assert denied_151.allowed is False
    assert denied_151.cycle_key == "2026-05"
    assert reset_month.allowed is True
    assert reset_month.cycle_key == "2026-06"


def test_durable_capacity_usage_does_not_reset_at_month_boundary():
    stack = make_entitlement_stack(plan_code=PlanCode.STARTER)
    may = datetime(2026, 5, 31, 23, 59, tzinfo=timezone.utc)
    june = datetime(2026, 6, 1, 0, 1, tzinfo=timezone.utc)
    stack.usage_repo.active_matters = 5
    stack.usage_repo.document_count = 12
    stack.usage_repo.storage_bytes = 128 * 1024 * 1024
    set_usage(
        stack,
        action=ActionKey.GENERATE_HEARING_PACKET,
        plan_code=PlanCode.STARTER,
        limit_key="hearing_packets_monthly",
        used=3,
        now=may,
    )

    may_snapshot = stack.entitlement_service.get_snapshot(BIZ, user_id=USER, now=may)
    june_snapshot = stack.entitlement_service.get_snapshot(BIZ, user_id=USER, now=june)

    for snapshot in (may_snapshot, june_snapshot):
        active_matters = snapshot.usage["active_matters"]
        documents = snapshot.usage["linked_documents"]
        assert active_matters.used == 5
        assert (
            active_matters.limit == EXPECTED_LIMITS[PlanCode.STARTER]["active_matters"]
        )
        assert active_matters.cycle_scope == "current"
        assert active_matters.reset_label == "Current workspace total"
        assert active_matters.is_exceeded is True
        assert documents.used == 12
        assert documents.cycle_scope == "current"

    assert may_snapshot.usage["hearing_packets"].used == 3
    assert may_snapshot.usage["hearing_packets"].cycle_key == "2026-05"
    assert june_snapshot.usage["hearing_packets"].used == 0
    assert june_snapshot.usage["hearing_packets"].cycle_key == "2026-06"


def test_downgrade_marks_over_limit_resources_and_paid_renewal_restores_without_deleting():
    stack = make_entitlement_stack(plan_code=PlanCode.PROFESSIONAL)
    stack.usage_repo.active_matters = 25
    stack.usage_repo.kb_entries = 50

    downgraded = stack.subscription_service.handle_downgrade(BIZ, PlanCode.FREE)
    restored = stack.subscription_service.handle_paid_activation(
        BIZ, PlanCode.PROFESSIONAL
    )

    assert downgraded == {
        "matters_marked_inactive": 24,
        "kb_entries_deactivated": 47,
        "custom_tools_disabled": 0,
    }
    assert restored == {
        "matters_restored": 0,
        "kb_entries_restored": 0,
        "custom_tools_restored": 0,
    }
    assert stack.usage_repo.marked == 24
    assert stack.usage_repo.kb_deactivated == 47

    stack.usage_repo.active_matters = 1
    stack.usage_repo.kb_entries = 3
    restored_after_slots_open = stack.subscription_service.handle_paid_activation(
        BIZ, PlanCode.PROFESSIONAL
    )
    assert restored_after_slots_open == {
        "matters_restored": 24,
        "kb_entries_restored": 47,
        "custom_tools_restored": 0,
    }


def test_downgrade_disables_custom_tools_and_paid_activation_restores_available_slots():
    stack = make_entitlement_stack(plan_code=PlanCode.CHAMBERS)
    stack.usage_repo.custom_tools = 5
    stack.usage_repo.custom_tools_enabled = 5

    downgraded = stack.subscription_service.handle_downgrade(BIZ, PlanCode.FREE)
    restored = stack.subscription_service.handle_paid_activation(
        BIZ, PlanCode.PROFESSIONAL
    )

    assert downgraded["custom_tools_disabled"] == 5
    assert restored["custom_tools_restored"] == 3
    assert stack.usage_repo.custom_tools_enabled == 3
    assert stack.usage_repo.custom_tools_disabled == 2


def test_cancelled_subscription_preserves_access_until_period_end_then_falls_back_to_free():
    period_end = NOW + timedelta(days=7)
    stack = make_entitlement_stack(
        subscription=subscription_doc(
            PlanCode.PROFESSIONAL,
            status=SubscriptionStatus.CANCELLED,
            period_end=period_end,
        )
    )

    before, before_status, _, _ = stack.entitlement_service.resolve_effective_plan(
        BIZ, user_id=USER, now=NOW
    )
    after, after_status, _, _ = stack.entitlement_service.resolve_effective_plan(
        BIZ,
        user_id=USER,
        now=period_end + timedelta(seconds=1),
    )

    assert before == PlanCode.PROFESSIONAL
    assert before_status == SubscriptionStatus.CANCELLED
    assert after == PlanCode.FREE
    assert after_status == SubscriptionStatus.FREE


def test_expired_paid_access_lazily_enforces_effective_plan_capacity():
    usage_repo = FakeUsageRepo()
    usage_repo.active_matters = 5
    usage_repo.kb_entries = 6
    usage_repo.custom_tools = 4
    usage_repo.custom_tools_enabled = 4
    stack = make_entitlement_stack(
        subscription=subscription_doc(
            PlanCode.PROFESSIONAL,
            status=SubscriptionStatus.ACTIVE,
            period_end=NOW - timedelta(seconds=1),
        ),
        usage_repo=usage_repo,
    )

    plan_code, _, _, _ = stack.entitlement_service.resolve_effective_plan(
        BIZ, user_id=USER, now=NOW
    )

    assert plan_code == PlanCode.FREE
    assert usage_repo.marked == 4
    assert usage_repo.kb_deactivated == 3
    assert usage_repo.custom_tools_disabled == 4
    assert usage_repo.custom_tools_enabled == 0


def test_resource_counter_delta_is_idempotent_and_clamped():
    repo = FakeUsageRepo()
    service = BusinessModeResourceCounterService(repo)

    assert (
        service.record_delta(
            business_id=BIZ,
            resource="active_matters",
            delta=1,
            source="legal_matter_create",
            idempotency_key="matter_1:create",
        )
        == 1
    )
    assert (
        service.record_delta(
            business_id=BIZ,
            resource="active_matters",
            delta=1,
            source="legal_matter_create",
            idempotency_key="matter_1:create",
        )
        == 1
    )
    assert (
        service.record_delta(
            business_id=BIZ,
            resource="active_matters",
            delta=-5,
            source="legal_matter_delete",
            idempotency_key="matter_1:delete",
        )
        == 0
    )


def test_concurrent_different_plan_checkouts_create_distinct_intents():
    stack = make_payment_stack(PlanCode.FREE)

    starter = stack.payment_service.create_checkout(
        business_id=BIZ,
        user_id=USER,
        plan_code=PlanCode.STARTER,
        billing_cycle=BillingCycle.ANNUAL,
        current_plan_code=PlanCode.FREE,
    )
    professional = stack.payment_service.create_checkout(
        business_id=BIZ,
        user_id=USER,
        plan_code=PlanCode.PROFESSIONAL,
        billing_cycle=BillingCycle.ANNUAL,
        current_plan_code=PlanCode.FREE,
    )

    assert starter.checkout_intent_id != professional.checkout_intent_id
    assert starter.provider_order_id != professional.provider_order_id
    assert len(stack.checkout_repo.intents) == 2
