from services.business_mode.resource_counter_service import (
    BusinessModeResourceCounterService,
)

from .fakes import FakeUsageRepo


def test_resource_counter_delta_is_idempotent_and_scoped_by_business():
    repo = FakeUsageRepo()
    service = BusinessModeResourceCounterService(repo)

    first = service.record_delta(
        business_id="biz_1",
        resource="active_matters",
        delta=1,
        source="test_create",
        idempotency_key="matter:create:1",
    )
    duplicate = service.record_delta(
        business_id="biz_1",
        resource="active_matters",
        delta=1,
        source="test_create",
        idempotency_key="matter:create:1",
    )
    other_business = service.record_delta(
        business_id="biz_2",
        resource="active_matters",
        delta=1,
        source="test_create",
        idempotency_key="matter:create:2",
    )

    assert first == 1
    assert duplicate == 1
    assert other_business == 1
    assert repo.get_resource_count("biz_1", "active_matters") == 1
    assert repo.get_resource_count("biz_2", "active_matters") == 1


def test_resource_counter_clamps_decrement_at_zero():
    repo = FakeUsageRepo()
    service = BusinessModeResourceCounterService(repo)

    count = service.record_delta(
        business_id="biz_1",
        resource="custom_tools",
        delta=-1,
        source="test_delete",
        idempotency_key="custom_tool:delete:1",
    )

    assert count == 0
