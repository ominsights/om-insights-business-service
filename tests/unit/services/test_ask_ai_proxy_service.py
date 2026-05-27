from types import SimpleNamespace

import pytest

from adapters.context_engine_adapter import ContextEngineHttpResult
from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.ask_ai_proxy_service import AskAiProxyService
from services.ask_ai.dependencies import AskAiDependencies
from services.ask_ai.types import AskAiIdentity, AskAiProxyServiceError


class _BusinessRepo:
    def get_by_id(self, business_id):
        return SimpleNamespace(business_id=business_id, domain="legal", plan="free")


class _DocumentRepo:
    def search_by_filename(self, business_id, filename, limit=5):
        return []


class _ProjectRepo:
    pass


class _EntitlementService:
    def can_perform(self, **kwargs):
        return SimpleNamespace(allowed=True, current_plan="free")

    def resolve_effective_plan(self, *args, **kwargs):
        return ("free", None, None, None)


class _RateLimitService:
    def check_and_increment(self, **kwargs):
        return SimpleNamespace(allowed=True)


class _UsageService:
    def __init__(self):
        self.records = []

    def record_usage(self, **kwargs):
        self.records.append(kwargs)


class _FailingContextEngine:
    async def execute_query_proxy(self, payload, *, timeout_seconds, request_id=None):
        return ContextEngineHttpResult(
            status_code=500,
            payload={
                "success": False,
                "message": "No response returned.",
                "error_context": {
                    "location": "/service/.venv/lib/python3.11/site-packages/starlette/middleware/base.py",
                },
            },
            text="raw CE failure body",
            headers={"x-trace-id": "ce-trace-1"},
        )


@pytest.mark.asyncio
async def test_execute_query_sanitizes_non_200_context_engine_payload():
    usage_service = _UsageService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=AskAiDependencies(
            business_repo=_BusinessRepo(),
            document_repo=_DocumentRepo(),
            project_repo=_ProjectRepo(),
            context_engine_adapter=_FailingContextEngine(),
            entitlement_service=_EntitlementService(),
            rate_limit_service=_RateLimitService(),
            usage_service=usage_service,
            chat_session_service=None,
        ),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="What does the order say?", session_id="sess_1"),
            identity=AskAiIdentity(
                business_id="biz_1",
                entitlement_user_id="user_1",
                ce_user_id="user_1",
                user_role="owner",
                user={"id": "user_1"},
            ),
        )

    assert exc.value.status_code == 502
    assert exc.value.detail == {
        "code": "CE_ERROR",
        "message": "Ask AI is temporarily unavailable. Please try again.",
    }
    assert ".py" not in str(exc.value.detail)
    assert "starlette" not in str(exc.value.detail).lower()
    assert usage_service.records == []
