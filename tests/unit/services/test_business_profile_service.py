from types import SimpleNamespace

from models.business_profile import Business
from models.business_profile.entities import Contact, Location
from models.business_profile.profile import UpdateBusinessRequest
from services.business_profile.profile_service import ProfileService


def _business(plan: str = "starter", name: str = "OmInsights Demo Chambers") -> Business:
    return Business(
        business_id="biz_1",
        business_name=name,
        domain="legal",
        subdomain="litigation",
        category="Litigation",
        location=Location(city="Pune", area="Shivajinagar"),
        contact=Contact(phone="+919999999999", email="founder@ominsights.in"),
        owner_name="Demo Lawyer",
        owner_email="demo.lawyer@ominsights.in",
        plan=plan,
    )


class FakeBusinessRepo:
    def __init__(self, business: Business):
        self.business = business
        self.updates = []

    def get_by_id(self, business_id: str):
        assert business_id == self.business.business_id
        return self.business

    def update(self, business_id: str, updates: dict):
        assert business_id == self.business.business_id
        self.updates.append(dict(updates))
        if "business_name" in updates:
            self.business.business_name = updates["business_name"]
        return self.business


class FakeEffectivePlanResolver:
    def __init__(self, plan: str):
        self.plan = plan
        self.calls = []

    def resolve_effective_plan(self, business_id: str, **kwargs):
        self.calls.append((business_id, kwargs))
        return SimpleNamespace(value=self.plan), SimpleNamespace(value="active"), None, None


def test_update_profile_persists_non_empty_updates():
    repo = FakeBusinessRepo(_business())
    service = ProfileService(repo)

    response = service.update_profile("biz_1", UpdateBusinessRequest(business_name="Updated Demo Chambers"))

    assert response is not None
    assert response.business_name == "Updated Demo Chambers"
    assert repo.updates[0]["business_name"] == "Updated Demo Chambers"


def test_get_profile_keeps_lightweight_legacy_plan_without_billing_resolution():
    resolver = FakeEffectivePlanResolver("chambers")
    repo = FakeBusinessRepo(_business(plan="starter"))
    service = ProfileService(repo, effective_plan_resolver_factory=lambda: resolver)

    response = service.get_profile("biz_1")

    assert response is not None
    assert response.plan == "starter"
    assert resolver.calls == []


def test_get_owner_profile_returns_authoritative_effective_plan():
    resolver = FakeEffectivePlanResolver("chambers")
    repo = FakeBusinessRepo(_business(plan="starter"))
    service = ProfileService(repo, effective_plan_resolver_factory=lambda: resolver)

    response = service.get_owner_profile("biz_1", user_id="user_1")

    assert response is not None
    assert response.plan == "chambers"
    assert resolver.calls == [
        (
            "biz_1",
            {
                "user_id": "user_1",
                "legacy_plan": "starter",
            },
        )
    ]


def test_update_owner_profile_returns_authoritative_effective_plan():
    resolver = FakeEffectivePlanResolver("chambers")
    repo = FakeBusinessRepo(_business(plan="starter"))
    service = ProfileService(repo, effective_plan_resolver_factory=lambda: resolver)

    response = service.update_owner_profile(
        "biz_1",
        UpdateBusinessRequest(business_name="Updated Demo Chambers"),
        user_id="user_1",
    )

    assert response is not None
    assert response.business_name == "Updated Demo Chambers"
    assert response.plan == "chambers"
