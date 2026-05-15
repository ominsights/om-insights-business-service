from services.business_mode.plan_service import PlanService


class FakePlanRepo:
    def __init__(self, docs):
        self.docs = docs

    def list_active(self):
        return list(self.docs)

    def find_by_code(self, code):
        return next((doc for doc in self.docs if doc["plan_code"] == code), None)


def test_fallback_catalog_contains_india_launch_plans():
    service = PlanService()
    codes = [plan.plan_code.value for plan in service.get_catalog()]

    assert codes == ["free", "starter", "professional", "chambers", "enterprise"]
    assert service.get_limit("professional", "active_matters") == 25
    assert service.get_limit("chambers", "team_seats") == 3
    checkout_flags = {
        plan.plan_code.value: plan.self_serve_checkout_enabled
        for plan in service.get_catalog()
    }
    assert checkout_flags == {
        "free": False,
        "starter": True,
        "professional": True,
        "chambers": True,
        "enterprise": False,
    }


def test_normalizes_legacy_plan_names():
    service = PlanService()

    assert service.normalize_plan_code("pro").value == "professional"
    assert service.normalize_plan_code("firm").value == "chambers"
    assert service.normalize_plan_code("missing").value == "free"


def test_recommended_plan_moves_up_from_free():
    service = PlanService()

    assert service.recommended_plan_for("active_matters", "free").value == "starter"
    assert (
        service.recommended_plan_for("custom_tools", "starter").value == "professional"
    )


def test_plan_config_doc_with_empty_runtime_fields_uses_fallbacks():
    service = PlanService(
        FakePlanRepo(
            [
                {
                    "plan_code": "free",
                    "display_name": "Free",
                    "price_monthly_inr": 0,
                    "price_annual_inr": 0,
                    "limits": {"active_matters": 1},
                    "rate_limits": {},
                    "action_keys": [],
                    "cost_unit_weights": {},
                    "sort_order": 0,
                    "is_active": True,
                }
            ]
        )
    )

    plan = service.get_plan("free")

    assert plan.rate_limits == {"query_per_minute": 10, "general_per_minute": 30}
    assert plan.cost_unit_weights["hearing_packet"] == 5
    assert plan.action_keys
    assert plan.self_serve_checkout_enabled is False


def test_legacy_plan_config_doc_defaults_self_serve_checkout_from_annual_price():
    service = PlanService(
        FakePlanRepo(
            [
                {
                    "plan_code": "professional",
                    "display_name": "Professional",
                    "price_monthly_inr": 899,
                    "price_annual_inr": "8999",
                    "limits": {"active_matters": 25},
                    "rate_limits": {},
                    "action_keys": [],
                    "cost_unit_weights": {},
                    "sort_order": 2,
                    "is_active": True,
                }
            ]
        )
    )

    plan = service.get_plan("professional")

    assert plan.self_serve_checkout_enabled is True
