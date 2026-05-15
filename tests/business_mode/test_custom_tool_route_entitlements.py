from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.v1.user.tools import custom_tool_routes as routes

BIZ = "biz_custom_route"
USER = "user_custom_route"


class FakeCustomToolService:
    def __init__(self):
        self.allow_plan_disabled_enable = None

    def get_tool(self, tool_id: str, business_id: str):
        if tool_id != "tool_1" or business_id != BIZ:
            return None
        return {"tool_id": tool_id, "enabled": False, "disabled_by_plan": True}

    def toggle_tool(
        self,
        tool_id: str,
        business_id: str,
        *,
        allow_plan_disabled_enable: bool = False,
    ):
        self.allow_plan_disabled_enable = allow_plan_disabled_enable
        return {
            "tool_id": tool_id,
            "business_id": business_id,
            "enabled": True,
            "disabled_by_plan": False,
        }


def _entitlement_service_with_custom_tool_usage(*, used: int, limit: int):
    snapshot = SimpleNamespace(
        usage={"custom_tools": SimpleNamespace(used=used, limit=limit)}
    )
    return SimpleNamespace(get_snapshot=lambda **_kwargs: snapshot)


@pytest.mark.asyncio
async def test_toggle_custom_tool_blocks_plan_disabled_tool_when_account_is_over_limit(
    monkeypatch,
):
    service = FakeCustomToolService()
    monkeypatch.setattr(
        routes, "_ensure_custom_tool_authoring_enabled", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        routes,
        "get_entitlement_service",
        lambda: _entitlement_service_with_custom_tool_usage(used=4, limit=3),
    )

    with pytest.raises(HTTPException) as exc_info:
        await routes.toggle_custom_tool(
            "tool_1",
            current_user={"business_id": BIZ, "sub": USER},
            service=service,
        )

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["code"] == "CUSTOM_TOOL_PLAN_DISABLED"
    assert service.allow_plan_disabled_enable is None


@pytest.mark.asyncio
async def test_toggle_custom_tool_blocks_plan_disabled_tool_when_account_is_at_limit(
    monkeypatch,
):
    service = FakeCustomToolService()
    monkeypatch.setattr(
        routes, "_ensure_custom_tool_authoring_enabled", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        routes,
        "get_entitlement_service",
        lambda: _entitlement_service_with_custom_tool_usage(used=3, limit=3),
    )

    with pytest.raises(HTTPException) as exc_info:
        await routes.toggle_custom_tool(
            "tool_1",
            current_user={"business_id": BIZ, "sub": USER},
            service=service,
        )

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail["code"] == "CUSTOM_TOOL_PLAN_DISABLED"
    assert service.allow_plan_disabled_enable is None


@pytest.mark.asyncio
async def test_toggle_custom_tool_allows_plan_disabled_tool_when_account_has_spare_capacity(
    monkeypatch,
):
    service = FakeCustomToolService()
    monkeypatch.setattr(
        routes, "_ensure_custom_tool_authoring_enabled", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        routes,
        "get_entitlement_service",
        lambda: _entitlement_service_with_custom_tool_usage(used=2, limit=3),
    )

    result = await routes.toggle_custom_tool(
        "tool_1",
        current_user={"business_id": BIZ, "sub": USER},
        service=service,
    )

    assert service.allow_plan_disabled_enable is True
    assert result["data"]["enabled"] is True
