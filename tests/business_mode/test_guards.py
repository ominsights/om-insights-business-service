import pytest

from api.v1.business_mode.dependencies import BusinessModeScope
from api.v1.business_mode.enums import ActionKey
from api.v1.business_mode.guards import check_entitlement, entitlement_exception, rate_limit_http_exception
from api.v1.business_mode.models import EntitlementDecision, RateLimitDecision
from exceptions import EntitlementDeniedException


def test_denial_domain_exception_shape():
    decision = EntitlementDecision(
        allowed=False,
        action_key=ActionKey.CREATE_LEGAL_MATTER,
        reason="Your Free plan includes 1 active matter.",
        current_plan="free",
        recommended_plan="starter",
        used=1,
        limit=1,
    )

    exc = entitlement_exception(decision)

    assert isinstance(exc, EntitlementDeniedException)
    assert exc.details == {
        "code": "ENTITLEMENT_LIMIT_REACHED",
        "message": "Your Free plan includes 1 active matter.",
        "action": "create_legal_matter",
        "current_plan": "free",
        "recommended_plan": "starter",
        "usage": {"used": 1, "limit": 1},
    }


def test_check_entitlement_raises_on_denial(monkeypatch):
    class FakeBundle:
        class EntitlementService:
            @staticmethod
            def can_perform(**kwargs):
                return EntitlementDecision(
                    allowed=False,
                    action_key=ActionKey.QUERY,
                    reason="No more queries.",
                    current_plan="free",
                    used=8,
                    limit=8,
                )

        entitlement_service = EntitlementService()

    monkeypatch.setattr("api.v1.business_mode.guards.get_business_mode_bundle", lambda: FakeBundle())
    scope = BusinessModeScope(business_id="biz_1", user_id="user_1", user_role="owner", user={})

    with pytest.raises(Exception) as exc_info:
        check_entitlement(action_key="query", scope=scope)

    assert isinstance(exc_info.value, EntitlementDeniedException)
    assert exc_info.value.details["code"] == "ENTITLEMENT_LIMIT_REACHED"


def test_rate_limit_http_exception_shape():
    decision = RateLimitDecision(
        allowed=False,
        scope="query",
        limit=10,
        used=11,
        retry_after_seconds=42,
        current_plan="free",
    )

    exc = rate_limit_http_exception(decision)

    assert exc.status_code == 429
    assert exc.headers == {"Retry-After": "42"}
    assert exc.detail["code"] == "RATE_LIMIT_REACHED"
    assert exc.detail["rate_limit"] == {"used": 11, "limit": 10, "retry_after_seconds": 42}


def test_check_entitlement_raises_on_rate_limit(monkeypatch):
    class FakeBundle:
        class EntitlementService:
            @staticmethod
            def can_perform(**kwargs):
                return EntitlementDecision(
                    allowed=True,
                    action_key=ActionKey.QUERY,
                    reason="Allowed",
                    current_plan="free",
                    used=1,
                    limit=8,
                )

        class RateLimitService:
            @staticmethod
            def check_and_increment(**kwargs):
                return RateLimitDecision(
                    allowed=False,
                    scope="query",
                    limit=10,
                    used=11,
                    retry_after_seconds=30,
                    current_plan="free",
                )

        entitlement_service = EntitlementService()
        rate_limit_service = RateLimitService()

    monkeypatch.setattr("api.v1.business_mode.guards.get_business_mode_bundle", lambda: FakeBundle())
    scope = BusinessModeScope(business_id="biz_1", user_id="user_1", user_role="owner", user={})

    with pytest.raises(Exception) as exc_info:
        check_entitlement(action_key="query", scope=scope)

    assert getattr(exc_info.value, "status_code") == 429
