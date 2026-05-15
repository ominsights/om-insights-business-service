import pytest

from api.v1.user.knowledge_base import entry_routes as kb_routes
from models.business_mode.enums import ActionKey

BIZ = "biz_kb_route"
USER = "user_kb_route"


class FakeKnowledgeBaseService:
    def __init__(self, entry: dict):
        self.entry = dict(entry)

    def get_entry(self, entry_id: str, business_id: str):
        if (
            self.entry["entry_id"] != entry_id
            or self.entry["business_id"] != business_id
        ):
            return None
        return dict(self.entry)

    def toggle_entry(self, entry_id: str, business_id: str):
        if (
            self.entry["entry_id"] != entry_id
            or self.entry["business_id"] != business_id
        ):
            return None
        next_active = not self.entry.get(
            "is_active", self.entry.get("status") == "active"
        )
        self.entry["is_active"] = next_active
        self.entry["status"] = "active" if next_active else "archived"
        if next_active:
            self.entry["disabled_by_plan"] = False
        return dict(self.entry)


@pytest.mark.asyncio
async def test_toggle_kb_entry_checks_entitlement_before_enabling_inactive_entry(
    monkeypatch,
):
    calls = []
    service = FakeKnowledgeBaseService(
        {
            "entry_id": "kb_1",
            "business_id": BIZ,
            "status": "archived",
            "is_active": False,
        }
    )
    monkeypatch.setattr(
        kb_routes, "check_entitlement", lambda **kwargs: calls.append(kwargs)
    )

    result = await kb_routes.toggle_kb_entry(
        "kb_1",
        current_user={"business_id": BIZ, "sub": USER},
        service=service,
    )

    assert calls[0]["action_key"] == ActionKey.CREATE_KB_ENTRY.value
    assert result["data"]["is_active"] is True
    assert result["data"]["disabled_by_plan"] is False


@pytest.mark.asyncio
async def test_toggle_kb_entry_does_not_check_entitlement_when_disabling_active_entry(
    monkeypatch,
):
    service = FakeKnowledgeBaseService(
        {"entry_id": "kb_1", "business_id": BIZ, "status": "active", "is_active": True}
    )
    monkeypatch.setattr(
        kb_routes,
        "check_entitlement",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("disabling must not consume capacity")
        ),
    )

    result = await kb_routes.toggle_kb_entry(
        "kb_1",
        current_user={"business_id": BIZ, "sub": USER},
        service=service,
    )

    assert result["data"]["is_active"] is False
    assert result["data"]["status"] == "archived"
