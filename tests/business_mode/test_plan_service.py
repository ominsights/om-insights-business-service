from api.v1.business_mode.plan_service import PlanService


def test_fallback_catalog_contains_india_launch_plans():
    service = PlanService()
    codes = [plan.plan_code.value for plan in service.get_catalog()]

    assert codes == ["free", "starter", "professional", "chambers", "enterprise"]
    assert service.get_limit("professional", "active_matters") == 25
    assert service.get_limit("chambers", "team_seats") == 3


def test_normalizes_legacy_plan_names():
    service = PlanService()

    assert service.normalize_plan_code("pro").value == "professional"
    assert service.normalize_plan_code("firm").value == "chambers"
    assert service.normalize_plan_code("missing").value == "free"


def test_recommended_plan_moves_up_from_free():
    service = PlanService()

    assert service.recommended_plan_for("active_matters", "free").value == "starter"
    assert service.recommended_plan_for("custom_tools", "starter").value == "professional"

