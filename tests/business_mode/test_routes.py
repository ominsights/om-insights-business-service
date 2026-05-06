from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.business_mode.dependencies import (
    BusinessModeScope,
    get_business_mode_scope,
    get_entitlement_service,
    get_payment_service,
    get_plan_service,
)
from api.v1.business_mode.models import EntitlementSnapshot
from api.v1.business_mode.payment_routes import router as payment_router
from api.v1.business_mode.plan_service import PlanService
from api.v1.business_mode.router import router
from api.v1.business_mode.webhook_routes import router as webhook_router


def test_plan_catalog_route_returns_success_envelope():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_plan_service] = lambda: PlanService()

    response = TestClient(app).get("/businesses/me/plans")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["plans"][0]["plan_code"] == "free"
    starter = next(plan for plan in payload["data"]["plans"] if plan["plan_code"] == "starter")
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

    response = TestClient(app).get("/businesses/me/subscription")

    assert response.status_code == 200
    assert response.json()["data"]["plan"] == "free"
    assert "entitlements" in response.json()["data"]


def test_checkout_route_uses_authenticated_scope(monkeypatch):
    from api.v1.business_mode import payment_routes
    from api.v1.business_mode.enums import PlanCode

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

    class FakeBundle:
        entitlement_service = FakeEntitlementService()
        rate_limit_service = FakeRateLimitService()

    monkeypatch.setattr(payment_routes, "get_business_mode_bundle", lambda: FakeBundle())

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
        def create_checkout(self, *, business_id, user_id, plan_code, billing_cycle, current_plan_code=None):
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

    response = TestClient(app).post(
        "/businesses/me/subscription/checkout",
        json={"plan_code": "professional", "billing_cycle": "annual"},
    )

    assert response.status_code == 201
    assert response.json()["data"]["checkout"]["checkout_intent_id"] == "checkout_1"


def test_webhook_route_is_signature_authenticated_not_jwt_authenticated():
    class FakePaymentService:
        def process_webhook(self, *, raw_body, signature, provider_event_id=None):
            assert signature == "fake"
            assert provider_event_id == "evt_header_1"
            assert raw_body
            return {"status": "processed", "event_id": provider_event_id}

    app = FastAPI()
    app.include_router(webhook_router)
    app.dependency_overrides[get_payment_service] = lambda: FakePaymentService()

    response = TestClient(app).post(
        "/webhooks/razorpay",
        headers={"X-Razorpay-Signature": "fake", "X-Razorpay-Event-Id": "evt_header_1"},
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
        headers={"X-Razorpay-Signature": "fake", "Content-Type": "application/json"},
        content=b"{" + b'"x":"' + (b"a" * (64 * 1024)) + b'"}',
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "PAYLOAD_TOO_LARGE"
