from datetime import datetime, timezone

import pytest

from services.billing_entitlements.plan_service import PlanService
from services.billing_entitlements.subscription_service import SubscriptionService

from .fakes import (
    FakeCapacityEnforcementService,
    FakeGrantRepo,
    FakeSubscriptionRepo,
    FakeUsageRepo,
)


def make_service(repo=None, grants=None):
    usage = repo or FakeUsageRepo()
    return (
        SubscriptionService(
            subscription_repo=FakeSubscriptionRepo(),
            grant_repo=FakeGrantRepo(grants),
            resource_count_repo=usage,
            plan_service=PlanService(),
            capacity_enforcement_service=FakeCapacityEnforcementService(usage),
        ),
        usage,
    )


def test_create_access_grant_sets_expiry():
    service, _ = make_service()

    grant = service.create_access_grant(
        business_id="biz_1",
        grant_type="trial",
        plan_code="professional",
        duration_days=14,
        granted_by="admin",
        starts_at=datetime(2026, 5, 5, tzinfo=timezone.utc),
    )

    assert grant.expires_at.isoformat().startswith("2026-05-19")
    assert grant.granted_to_user_id is None


def test_invalid_status_transition_rejected():
    service, _ = make_service()

    with pytest.raises(ValueError):
        service.transition_status(business_id="biz_1", new_status="expired")


def test_handle_downgrade_marks_over_limit_without_delete():
    service, repo = make_service()
    repo.active_matters = 4
    repo.kb_entries = 6

    result = service.handle_downgrade("biz_1", "free")

    assert result == {
        "matters_marked_inactive": 3,
        "kb_entries_deactivated": 3,
        "custom_tools_disabled": 0,
    }
