from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.business_mode.dependencies import BusinessModeScope, get_business_mode_scope, get_entitlement_service, get_plan_service
from api.v1.business_mode.models import EntitlementSnapshot
from api.v1.business_mode.router import router
from api.v1.business_mode.plan_service import PlanService


def test_plan_catalog_route_returns_success_envelope():
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_plan_service] = lambda: PlanService()

    response = TestClient(app).get("/businesses/me/plans")

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["data"]["plans"][0]["plan_code"] == "free"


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

