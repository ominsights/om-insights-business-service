from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from models.billing_entitlements.enums import ActionKey
from services.billing_entitlements.entitlement_service import EntitlementService
from services.billing_entitlements.plan_service import PlanService
from services.billing_entitlements.usage_service import UsageService

from .fakes import (
    FakeCapacityEnforcementService,
    FakeGrantRepo,
    FakeSubscriptionRepo,
    FakeUsageRepo,
)


class FakeBusinessRepo:
    def __init__(self, plan=None):
        self.plan = plan

    def get_by_id(self, business_id):
        del business_id
        return SimpleNamespace(plan=self.plan) if self.plan is not None else None


def make_service(subscription=None, grants=None, usage_repo=None, legacy_business_plan=None):
    plan = PlanService()
    repo = usage_repo or FakeUsageRepo()
    return EntitlementService(
        plan_service=plan,
        usage_service=UsageService(repo, repo, plan),
        resource_count_repo=repo,
        subscription_repo=FakeSubscriptionRepo(subscription),
        grant_repo=FakeGrantRepo(grants),
        capacity_enforcement_service=FakeCapacityEnforcementService(repo),
        business_repo=(FakeBusinessRepo(legacy_business_plan) if legacy_business_plan is not None else None),
    )


def test_no_subscription_defaults_to_free():
    service = make_service()

    plan_code, status, _, _ = service.resolve_effective_plan("biz_1")

    assert plan_code.value == "free"
    assert status.value == "free"


def test_legacy_business_plan_applies_only_without_subscription_record():
    service = make_service(legacy_business_plan="professional")

    plan_code, status, _, _ = service.resolve_effective_plan("biz_1")

    assert plan_code.value == "professional"
    assert status.value == "active"


def test_expired_subscription_suppresses_legacy_paid_profile_plan():
    now = datetime.now(timezone.utc)
    repo = FakeUsageRepo()
    repo.active_matters = 25
    service = make_service(
        subscription={
            "business_id": "biz_1",
            "plan_code": "professional",
            "status": "active",
            "period_end": now - timedelta(days=1),
        },
        usage_repo=repo,
        legacy_business_plan="professional",
    )

    plan_code, status, subscription, _ = service.resolve_effective_plan("biz_1", now=now)

    assert plan_code.value == "free"
    assert status.value == "free"
    assert subscription is not None
    assert repo.marked == 24


def test_active_subscription_suppresses_higher_legacy_profile_plan():
    now = datetime.now(timezone.utc)
    service = make_service(
        subscription={
            "business_id": "biz_1",
            "plan_code": "starter",
            "status": "active",
            "period_end": now + timedelta(days=30),
        },
        legacy_business_plan="professional",
    )

    plan_code, status, subscription, _ = service.resolve_effective_plan("biz_1", now=now)

    assert plan_code.value == "starter"
    assert status.value == "active"
    assert subscription is not None


def test_higher_access_grant_overrides_lower_subscription_access():
    now = datetime.now(timezone.utc)
    service = make_service(
        subscription={
            "business_id": "biz_1",
            "plan_code": "starter",
            "status": "active",
        },
        grants=[
            {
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
            }
        ],
    )

    plan_code, _, _, grant = service.resolve_effective_plan("biz_1", now=now)

    assert plan_code.value == "professional"
    assert grant is not None


def test_higher_subscription_overrides_lower_active_grant():
    now = datetime.now(timezone.utc)
    service = make_service(
        subscription={
            "business_id": "biz_1",
            "plan_code": "professional",
            "status": "active",
        },
        grants=[
            {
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
            }
        ],
    )

    plan_code, status, subscription, grant = service.resolve_effective_plan("biz_1", now=now)

    assert plan_code.value == "professional"
    assert status.value == "active"
    assert subscription is not None
    assert grant is None


def test_equal_founding_grant_and_paid_subscription_suppresses_background_grant_display():
    now = datetime.now(timezone.utc)
    service = make_service(
        subscription={
            "business_id": "biz_1",
            "plan_code": "professional",
            "status": "active",
        },
        grants=[
            {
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
            }
        ],
    )

    plan_code, status, subscription, grant = service.resolve_effective_plan("biz_1", now=now)

    assert plan_code.value == "professional"
    assert status.value == "active"
    assert subscription is not None
    assert grant is None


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
        subscription={
            "business_id": "biz_1",
            "plan_code": "starter",
            "status": "active",
        },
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
    usage = UsageService(repo, repo, plan)
    service = EntitlementService(
        plan_service=plan,
        usage_service=usage,
        resource_count_repo=repo,
        subscription_repo=FakeSubscriptionRepo(),
        grant_repo=FakeGrantRepo(),
        capacity_enforcement_service=FakeCapacityEnforcementService(repo),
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
