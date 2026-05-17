from datetime import datetime, timezone

from services.billing_entitlements.plan_service import PlanService
from services.billing_entitlements.rate_limit_service import RateLimitService

from .fakes import FakeRateLimitRepo


def test_free_query_rate_limit_blocks_above_per_minute_limit():
    repo = FakeRateLimitRepo()
    service = RateLimitService(repo=repo, plan_service=PlanService())
    now = datetime(2026, 5, 5, 12, 30, 12, tzinfo=timezone.utc)

    decisions = [
        service.check_and_increment(
            business_id="biz_1",
            user_id="user_1",
            action_key="query",
            plan_code="free",
            now=now,
        )
        for _ in range(11)
    ]

    assert all(item.allowed for item in decisions[:10])
    assert decisions[10].allowed is False
    assert decisions[10].limit == 10
    assert decisions[10].retry_after_seconds == 48


def test_query_rate_limit_idempotency_key_dedupes_retries():
    repo = FakeRateLimitRepo()
    service = RateLimitService(repo=repo, plan_service=PlanService())
    now = datetime(2026, 5, 5, 12, 30, 12, tzinfo=timezone.utc)

    first = service.check_and_increment(
        business_id="biz_1",
        user_id="user_1",
        action_key="query",
        plan_code="free",
        idempotency_key="retry-key-1",
        now=now,
    )
    replay = service.check_and_increment(
        business_id="biz_1",
        user_id="user_1",
        action_key="query",
        plan_code="free",
        idempotency_key="retry-key-1",
        now=now,
    )

    assert first.allowed is True
    assert replay.allowed is True
    assert first.used == 1
    assert replay.used == 1


def test_general_rate_limit_uses_general_bucket():
    repo = FakeRateLimitRepo()
    service = RateLimitService(repo=repo, plan_service=PlanService())
    now = datetime(2026, 5, 5, 12, 30, 0, tzinfo=timezone.utc)

    decision = service.check_and_increment(
        business_id="biz_1",
        user_id="user_1",
        action_key="create_legal_matter",
        plan_code="free",
        now=now,
    )

    assert decision.allowed is True
    assert decision.scope == "general"
    assert decision.limit == 30
