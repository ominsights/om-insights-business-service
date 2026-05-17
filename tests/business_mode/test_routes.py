from fastapi import FastAPI
from fastapi.testclient import TestClient

from adapters.payments.payment_adapters import PaymentProviderError
from api.v1.billing.dependencies import (
    BusinessModeScope,
    get_business_mode_scope,
    get_entitlement_service,
    get_payment_service,
    get_plan_service,
    get_rate_limit_service,
)
from api.v1.billing.payment_routes import router as payment_router
from api.v1.billing.routes import router
from api.v1.billing.webhook_routes import router as webhook_router
from models.business_mode.models import EntitlementSnapshot
from services.business_mode.plan_service import PlanService


def test_plan_catalog_route_returns_success_envelope():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_plan_service] = lambda: PlanService()

    response = TestClient(app).get("/businesses/me/plans")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["plans"][0]["plan_code"] == "free"
    starter = next(
        plan for plan in payload["data"]["plans"] if plan["plan_code"] == "starter"
    )
    assert starter["rate_limits"] == {"query_per_minute": 20, "general_per_minute": 60}


def test_subscription_route_returns_snapshot_contract():
    class FakeEntitlementService:
        def get_snapshot(self, business_id, *, user_id=None, user_role="owner"):
            plan = PlanService().get_plan("free")
            return EntitlementSnapshot(
                business_id=business_id,
                effective_plan="free",
                status="free",
                limits=plan.limits,
                usage={},
            )

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_business_mode_scope] = lambda: BusinessModeScope(
        business_id="biz_1",
        user_id="user_1",
        user_role="owner",
        user={},
    )
    app.dependency_overrides[get_entitlement_service] = lambda: FakeEntitlementService()
    app.dependency_overrides[get_payment_service] = lambda: type(
        "FakePaymentService",
        (),
        {"get_pending_downgrade": lambda self, business_id: None},
    )()

    response = TestClient(app).get("/businesses/me/subscription")

    assert response.status_code == 200
    assert response.json()["data"]["plan"] == "free"
    assert "entitlements" in response.json()["data"]
    assert response.json()["data"]["pending_plan_change"] is None


def test_checkout_route_uses_authenticated_scope():
    from models.business_mode.enums import PlanCode

    class FakeEntitlementService:
        def resolve_effective_plan(self, business_id, *, user_id=None):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            return PlanCode.FREE, None, None, None

    class FakeRateLimitDecision:
        allowed = True

    class FakeRateLimitService:
        def check_and_increment(self, *, business_id, user_id, action_key, plan_code):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            assert action_key == "create_checkout"
            assert plan_code == PlanCode.FREE
            return FakeRateLimitDecision()

    class FakeCheckout:
        def model_dump(self, mode="json"):
            return {
                "checkout_intent_id": "checkout_1",
                "business_id": "biz_1",
                "plan_code": "professional",
                "billing_cycle": "annual",
                "checkout_options": {"key": "rzp_test_ominsights"},
            }

    class FakePaymentService:
        def create_checkout(
            self,
            *,
            business_id,
            user_id,
            plan_code,
            billing_cycle,
            current_plan_code=None,
        ):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            assert plan_code == "professional"
            assert billing_cycle.value == "annual"
            assert current_plan_code.value == "free"
            return FakeCheckout()

    app = FastAPI()
    app.include_router(payment_router)
    app.dependency_overrides[get_business_mode_scope] = lambda: BusinessModeScope(
        business_id="biz_1",
        user_id="user_1",
        user_role="owner",
        user={},
    )
    app.dependency_overrides[get_payment_service] = lambda: FakePaymentService()
    app.dependency_overrides[get_entitlement_service] = lambda: FakeEntitlementService()
    app.dependency_overrides[get_rate_limit_service] = lambda: FakeRateLimitService()

    response = TestClient(app).post(
        "/businesses/me/subscription/checkout",
        json={"plan_code": "professional", "billing_cycle": "annual"},
    )

    assert response.status_code == 201
    assert response.json()["data"]["checkout"]["checkout_intent_id"] == "checkout_1"


def test_checkout_route_preserves_provider_error_status():
    from models.business_mode.enums import PlanCode

    class FakeEntitlementService:
        def resolve_effective_plan(self, business_id, *, user_id=None):
            return PlanCode.FREE, None, None, None

    class FakeRateLimitDecision:
        allowed = True

    class FakeRateLimitService:
        def check_and_increment(self, **_kwargs):
            return FakeRateLimitDecision()

    class FakePaymentService:
        def create_checkout(self, **_kwargs):
            raise PaymentProviderError(
                "PAYMENT_PROVIDER_NOT_CONFIGURED",
                "Payment provider is not configured for this environment.",
                status_code=503,
                provider="razorpay",
            )

    app = FastAPI()
    app.include_router(payment_router)
    app.dependency_overrides[get_business_mode_scope] = lambda: BusinessModeScope(
        business_id="biz_1",
        user_id="user_1",
        user_role="owner",
        user={},
    )
    app.dependency_overrides[get_payment_service] = lambda: FakePaymentService()
    app.dependency_overrides[get_entitlement_service] = lambda: FakeEntitlementService()
    app.dependency_overrides[get_rate_limit_service] = lambda: FakeRateLimitService()

    response = TestClient(app).post(
        "/businesses/me/subscription/checkout",
        json={"plan_code": "professional", "billing_cycle": "annual"},
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "PAYMENT_PROVIDER_NOT_CONFIGURED"


def test_downgrade_request_route_records_authenticated_plan_change():
    from models.business_mode.enums import PlanCode

    class FakeEntitlementService:
        def resolve_effective_plan(self, business_id, *, user_id=None):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            return PlanCode.PROFESSIONAL, None, None, None

    class FakeRateLimitDecision:
        allowed = True

    class FakeRateLimitService:
        def check_and_increment(self, *, business_id, user_id, action_key, plan_code):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            assert action_key == "create_checkout"
            assert plan_code == PlanCode.PROFESSIONAL
            return FakeRateLimitDecision()

    class FakePlanChangeRequest:
        def model_dump(self, mode="json"):
            return {
                "plan_change_request_id": "planreq_1",
                "business_id": "biz_1",
                "current_plan_code": "professional",
                "target_plan_code": "starter",
                "status": "pending",
            }

    class FakePaymentService:
        def request_downgrade(
            self, *, business_id, user_id, target_plan_code, current_plan_code
        ):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            assert target_plan_code.value == "starter"
            assert current_plan_code.value == "professional"
            return FakePlanChangeRequest()

    app = FastAPI()
    app.include_router(payment_router)
    app.dependency_overrides[get_business_mode_scope] = lambda: BusinessModeScope(
        business_id="biz_1",
        user_id="user_1",
        user_role="owner",
        user={},
    )
    app.dependency_overrides[get_payment_service] = lambda: FakePaymentService()
    app.dependency_overrides[get_entitlement_service] = lambda: FakeEntitlementService()
    app.dependency_overrides[get_rate_limit_service] = lambda: FakeRateLimitService()

    response = TestClient(app).post(
        "/businesses/me/subscription/downgrade-request",
        json={"target_plan_code": "starter"},
    )

    assert response.status_code == 202
    assert response.json()["data"]["plan_change_request"]["status"] == "pending"


def test_enterprise_inquiry_route_records_authenticated_request():
    from models.business_mode.enums import PlanCode

    class FakeEntitlementService:
        def resolve_effective_plan(self, business_id, *, user_id=None):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            return PlanCode.CHAMBERS, None, None, None

    class FakeRateLimitDecision:
        allowed = True

    class FakeRateLimitService:
        def check_and_increment(self, *, business_id, user_id, action_key, plan_code):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            assert action_key == "enterprise_inquiry"
            assert plan_code == PlanCode.CHAMBERS
            return FakeRateLimitDecision()

    class FakeInquiry:
        def model_dump(self, mode="json"):
            return {
                "enterprise_inquiry_id": "enterprise_1",
                "business_id": "biz_1",
                "current_plan_code": "chambers",
                "contact_name": "Priya Rao",
                "work_email": "priya@example.com",
                "status": "received",
            }

    class FakePaymentService:
        def create_enterprise_inquiry(
            self, *, business_id, user_id, current_plan_code, request
        ):
            assert business_id == "biz_1"
            assert user_id == "user_1"
            assert current_plan_code.value == "chambers"
            assert request.work_email == "priya@example.com"
            assert request.expected_seats == 8
            return FakeInquiry()

    app = FastAPI()
    app.include_router(payment_router)
    app.dependency_overrides[get_business_mode_scope] = lambda: BusinessModeScope(
        business_id="biz_1",
        user_id="user_1",
        user_role="owner",
        user={},
    )
    app.dependency_overrides[get_payment_service] = lambda: FakePaymentService()
    app.dependency_overrides[get_entitlement_service] = lambda: FakeEntitlementService()
    app.dependency_overrides[get_rate_limit_service] = lambda: FakeRateLimitService()

    response = TestClient(app).post(
        "/businesses/me/subscription/enterprise-inquiry",
        json={
            "contact_name": "Priya Rao",
            "work_email": "Priya@Example.com",
            "phone": "+919123456789",
            "firm_name": "Rao Chambers",
            "expected_seats": 8,
            "message": "We need annual Enterprise billing.",
        },
    )

    assert response.status_code == 201
    payload = response.json()["data"]["enterprise_inquiry"]
    assert payload["enterprise_inquiry_id"] == "enterprise_1"
    assert payload["status"] == "received"


def test_webhook_route_is_signature_authenticated_not_jwt_authenticated():
    class FakePaymentService:
        def process_webhook(self, *, raw_body, signature, provider_event_id=None):
            assert signature == "unit_signature"
            assert provider_event_id == "evt_header_1"
            assert raw_body
            return {"status": "processed", "event_id": provider_event_id}

    app = FastAPI()
    app.include_router(webhook_router)
    app.dependency_overrides[get_payment_service] = lambda: FakePaymentService()

    response = TestClient(app).post(
        "/webhooks/razorpay",
        headers={
            "X-Razorpay-Signature": "unit_signature",
            "X-Razorpay-Event-Id": "evt_header_1",
        },
        json={"event": "payment.captured"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["status"] == "processed"


def test_webhook_route_rejects_oversized_payload_before_processing():
    class FakePaymentService:
        def process_webhook(self, *, raw_body, signature):
            raise AssertionError("oversized webhook should not reach payment service")

    app = FastAPI()
    app.include_router(webhook_router)
    app.dependency_overrides[get_payment_service] = lambda: FakePaymentService()

    response = TestClient(app).post(
        "/webhooks/razorpay",
        headers={
            "X-Razorpay-Signature": "unit_signature",
            "Content-Type": "application/json",
        },
        content=b"{" + b'"x":"' + (b"a" * (64 * 1024)) + b'"}',
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "PAYLOAD_TOO_LARGE"
