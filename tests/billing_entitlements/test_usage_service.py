from datetime import datetime, timezone

from models.billing_entitlements.enums import ActionKey
from models.billing_entitlements.models import UsageSummary
from services.billing_entitlements.plan_service import PlanService
from services.billing_entitlements.usage_service import UsageService

from .fakes import FakePlanRepo, FakeUsageRepo


def test_free_query_uses_daily_cycle_key():
    repo = FakeUsageRepo()
    usage = UsageService(repo, repo, PlanService())
    now = datetime(2026, 5, 5, 1, 2, tzinfo=timezone.utc)

    assert usage.cycle_key_for(ActionKey.QUERY, "free", now) == "2026-05-05"
    assert usage.cycle_key_for(ActionKey.QUERY, "starter", now) == "2026-05"


def test_record_usage_creates_event_and_summary():
    repo = FakeUsageRepo()
    usage = UsageService(repo, repo, PlanService())
    now = datetime(2026, 5, 5, tzinfo=timezone.utc)

    event = usage.record_usage(
        business_id="biz_1",
        user_id="user_1",
        action_key=ActionKey.GENERATE_HEARING_PACKET,
        plan_code="professional",
        now=now,
    )

    assert event.cost_units == 5
    assert len(repo.events) == 1
    assert repo.events[0]["action_key"] == "generate_hearing_packet"
    count, cycle_key = usage.get_action_count("biz_1", ActionKey.GENERATE_HEARING_PACKET, "professional", now)
    assert count == 1
    assert cycle_key == "2026-05"


def test_record_usage_idempotency_key_dedupes_query_retries():
    repo = FakeUsageRepo()
    usage = UsageService(repo, repo, PlanService())
    now = datetime(2026, 5, 5, tzinfo=timezone.utc)

    for _ in range(2):
        usage.record_usage(
            business_id="biz_1",
            user_id="user_1",
            action_key=ActionKey.QUERY,
            plan_code="free",
            metadata={"idempotency_key": "retry-key-1"},
            now=now,
        )

    assert len(repo.events) == 1
    count, cycle_key = usage.get_action_count("biz_1", ActionKey.QUERY, "free", now)
    assert count == 1
    assert cycle_key == "2026-05-05"


def test_record_usage_idempotency_key_dedupes_retry_across_cycle_boundary():
    repo = FakeUsageRepo()
    usage = UsageService(repo, repo, PlanService())

    usage.record_usage(
        business_id="biz_1",
        user_id="user_1",
        action_key=ActionKey.QUERY,
        plan_code="free",
        metadata={"idempotency_key": "retry-key-2"},
        now=datetime(2026, 5, 5, 23, 59, tzinfo=timezone.utc),
    )
    usage.record_usage(
        business_id="biz_1",
        user_id="user_1",
        action_key=ActionKey.QUERY,
        plan_code="free",
        metadata={"idempotency_key": "retry-key-2"},
        now=datetime(2026, 5, 6, 0, 1, tzinfo=timezone.utc),
    )

    assert len(repo.events) == 1
    day_one_count, _ = usage.get_action_count(
        "biz_1", ActionKey.QUERY, "free", datetime(2026, 5, 5, tzinfo=timezone.utc)
    )
    day_two_count, _ = usage.get_action_count(
        "biz_1", ActionKey.QUERY, "free", datetime(2026, 5, 6, tzinfo=timezone.utc)
    )
    assert day_one_count == 1
    assert day_two_count == 0


def test_record_usage_reads_cost_weight_from_plan_config():
    repo = FakeUsageRepo()
    plan_service = PlanService(
        FakePlanRepo(
            [
                {
                    "plan_code": "professional",
                    "display_name": "Professional",
                    "price_monthly_inr": 899,
                    "price_annual_inr": 8999,
                    "limits": {},
                    "rate_limits": {},
                    "action_keys": [],
                    "cost_unit_weights": {"hearing_packet": 9},
                    "sort_order": 2,
                    "is_active": True,
                }
            ]
        )
    )
    usage = UsageService(repo, repo, plan_service)
    now = datetime(2026, 5, 5, tzinfo=timezone.utc)

    event = usage.record_usage(
        business_id="biz_1",
        user_id="user_1",
        action_key=ActionKey.GENERATE_HEARING_PACKET,
        plan_code="professional",
        now=now,
    )

    assert event.cost_units == 9
    assert repo.summaries[("biz_1", "2026-05")]["cost_units"]["generate_hearing_packet"] == 9


def test_usage_summary_normalizes_legacy_enum_counter_shape():
    summary = UsageSummary.model_validate(
        {
            "business_id": "biz_1",
            "cycle_key": "2026-05-05",
            "counters": {"ActionKey": {"QUERY": 1}, "query": 2},
            "cost_units": {"ActionKey": {"QUERY": 3}},
        }
    )

    assert summary.counters == {"query": 3}
    assert summary.cost_units == {"query": 3}
