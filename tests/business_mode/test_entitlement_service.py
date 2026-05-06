from datetime import datetime, timedelta, timezone

from api.v1.business_mode.entitlement_service import EntitlementService
from api.v1.business_mode.enums import ActionKey
from api.v1.business_mode.plan_service import PlanService
from api.v1.business_mode.usage_service import UsageService

from .fakes import FakeGrantRepo, FakeSubscriptionRepo, FakeUsageRepo


def make_service(subscription=None, grants=None, usage_repo=None):
    plan = PlanService()
    repo = usage_repo or FakeUsageRepo()
    return EntitlementService(
        plan_service=plan,
        usage_service=UsageService(repo, plan),
        usage_repo=repo,
        subscription_repo=FakeSubscriptionRepo(subscription),
        grant_repo=FakeGrantRepo(grants),
    )


def test_no_subscription_defaults_to_free():
    service = make_service()

    plan_code, status, _, _ = service.resolve_effective_plan("biz_1")

    assert plan_code.value == "free"
    assert status.value == "free"


def test_higher_access_grant_overrides_lower_subscription_access():
    now = datetime.now(timezone.utc)
    service = make_service(
        subscription={"business_id": "biz_1", "plan_code": "starter", "status": "active"},
        grants=[{
            "grant_id": "grant_1",
            "business_id": "biz_1",
            "grant_type": "trial",
            "plan_code": "professional",
            "starts_at": now - timedelta(days=1),
            "expires_at": now + timedelta(days=1),
            "granted_by": "admin",
            "created_at": now,
            "updated_at": now,
            "revoked_at": None,
        }],
    )

    plan_code, _, _, grant = service.resolve_effective_plan("biz_1", now=now)

    assert plan_code.value == "professional"
    assert grant is not None


def test_higher_subscription_overrides_lower_active_grant():
    now = datetime.now(timezone.utc)
    service = make_service(
        subscription={"business_id": "biz_1", "plan_code": "professional", "status": "active"},
        grants=[{
            "grant_id": "grant_1",
            "business_id": "biz_1",
            "grant_type": "trial",
            "plan_code": "starter",
            "starts_at": now - timedelta(days=1),
            "expires_at": now + timedelta(days=1),
            "granted_by": "admin",
            "created_at": now,
            "updated_at": now,
            "revoked_at": None,
        }],
    )

    plan_code, status, subscription, grant = service.resolve_effective_plan("biz_1", now=now)

    assert plan_code.value == "professional"
    assert status.value == "active"
    assert subscription is not None
    assert grant is not None


def test_equal_founding_grant_and_paid_subscription_keeps_subscription_metadata():
    now = datetime.now(timezone.utc)
    service = make_service(
        subscription={"business_id": "biz_1", "plan_code": "professional", "status": "active"},
        grants=[{
            "grant_id": "grant_1",
            "business_id": "biz_1",
            "grant_type": "founding",
            "plan_code": "professional",
            "starts_at": now - timedelta(days=1),
            "expires_at": now + timedelta(days=90),
            "granted_by": "admin",
            "created_at": now,
            "updated_at": now,
            "revoked_at": None,
        }],
    )

    plan_code, status, subscription, grant = service.resolve_effective_plan("biz_1", now=now)

    assert plan_code.value == "professional"
    assert status.value == "active"
    assert subscription is not None
    assert grant is not None


def test_free_user_blocked_on_second_active_matter():
    repo = FakeUsageRepo()
    repo.active_matters = 1
    service = make_service(usage_repo=repo)

    decision = service.can_perform(business_id="biz_1", action_key=ActionKey.CREATE_LEGAL_MATTER)

    assert decision.allowed is False
    assert decision.reason == "Your Free plan includes 1 active matter."
    assert decision.denial_detail()["code"] == "ENTITLEMENT_LIMIT_REACHED"
    assert decision.recommended_plan.value == "starter"


def test_starter_third_matter_allowed_fourth_blocked():
    repo = FakeUsageRepo()
    service = make_service(
        subscription={"business_id": "biz_1", "plan_code": "starter", "status": "active"},
        usage_repo=repo,
    )

    repo.active_matters = 2
    assert service.can_perform(business_id="biz_1", action_key=ActionKey.CREATE_LEGAL_MATTER).allowed is True
    repo.active_matters = 3
    assert service.can_perform(business_id="biz_1", action_key=ActionKey.CREATE_LEGAL_MATTER).allowed is False


def test_free_snapshot_marks_ai_actions_as_daily_reset():
    service = make_service()

    snapshot = service.get_snapshot("biz_1")

    ai_actions = snapshot.usage["ai_actions"]
    assert ai_actions.limit == 8
    assert ai_actions.cycle_scope == "daily"
    assert ai_actions.reset_label == "Resets daily"


def test_free_daily_ai_action_limit_recommends_starter_monthly_plan():
    repo = FakeUsageRepo()
    plan = PlanService()
    now = datetime(2026, 5, 5, tzinfo=timezone.utc)
    usage = UsageService(repo, plan)
    service = EntitlementService(
        plan_service=plan,
        usage_service=usage,
        usage_repo=repo,
        subscription_repo=FakeSubscriptionRepo(),
        grant_repo=FakeGrantRepo(),
    )
    for _ in range(8):
        usage.record_usage(
            business_id="biz_1",
            user_id="user_1",
            action_key=ActionKey.QUERY,
            plan_code="free",
            now=now,
        )

    decision = service.can_perform(
        business_id="biz_1",
        action_key=ActionKey.QUERY,
        user_id="user_1",
        now=now,
    )

    assert decision.allowed is False
    assert decision.recommended_plan.value == "starter"
