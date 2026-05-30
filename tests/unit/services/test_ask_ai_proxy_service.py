from types import SimpleNamespace

import pytest

from adapters.context_engine_adapter import ContextEngineHttpResult
from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.ask_ai_proxy_service import AskAiProxyService
from services.ask_ai.dependencies import AskAiDependencies
from services.ask_ai.persistence import _persist_successful_query_turn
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


class _RecordingChatSessionService:
    def __init__(self):
        self.calls = []

    def record_query_turn(self, **kwargs):
        self.calls.append(kwargs)
        return {"persisted": True}


class _QuerySessionService(_RecordingChatSessionService):
    def ensure_query_session(self, **kwargs):
        return {
            "id": "session_canonical",
            "active_context": {
                "mode": "general",
                "documents": {"ids": [], "labels": []},
                "record": None,
                "knowledge": {"entry_ids": [], "labels": []},
                "origin": None,
                "revision": 0,
            },
        }

    def update_session_scope(self, **kwargs):
        return kwargs["session_scope"]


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
    assert exc.value.detail["code"] == "CE_ERROR"
    assert exc.value.detail["message"] == "Ask AI is temporarily unavailable. Please try again."
    assert exc.value.detail["session_id"] == "sess_1"
    assert exc.value.detail["scope_revision"] == 0
    assert ".py" not in str(exc.value.detail)
    assert "starlette" not in str(exc.value.detail).lower()
    assert usage_service.records == []


@pytest.mark.asyncio
async def test_execute_query_ce_failure_returns_canonical_session_recovery_context():
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=AskAiDependencies(
            business_repo=_BusinessRepo(),
            document_repo=_DocumentRepo(),
            project_repo=_ProjectRepo(),
            context_engine_adapter=_FailingContextEngine(),
            entitlement_service=_EntitlementService(),
            rate_limit_service=_RateLimitService(),
            usage_service=_UsageService(),
            chat_session_service=_QuerySessionService(),
        ),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="What does the order say?", client_session_id="local_1"),
            identity=AskAiIdentity(
                business_id="biz_1",
                entitlement_user_id="user_1",
                ce_user_id="user_1",
                user_role="owner",
                user={"id": "user_1"},
            ),
        )

    assert exc.value.status_code == 502
    assert exc.value.detail["code"] == "CE_ERROR"
    assert exc.value.detail["session_id"] == "session_canonical"
    assert exc.value.detail["scope_revision"] == 0
    assert exc.value.detail["active_context"]["mode"] == "general"


def test_query_persistence_keeps_main_selected_document_chat_in_sidebar():
    chat_service = _RecordingChatSessionService()
    request = AskAiRequest(
        query="Summarize this document",
        session_id="session_main",
        selected_context={
            "action": "replace",
            "mode": "documents",
            "documents": {"ids": ["doc-1"]},
            "origin": "ask_ai_picker",
        },
    )

    _persist_successful_query_turn(
        container=SimpleNamespace(chat_session_service=chat_service),
        request=request,
        ce_body={
            "session_id": "session_main",
            "request_id": "req-1",
            "active_tools": ["document_search"],
            "filters": {"document_ids": ["doc-1"]},
        },
        payload={"data": {"response": "Done.", "active_context": {"mode": "documents", "revision": 1}}},
        business_id="biz_1",
        user_id="user_1",
    )

    assert chat_service.calls[0]["document_id"] is None
    assert chat_service.calls[0]["surface"] == "ask_ai"


def test_query_persistence_marks_document_modal_sessions_only_for_document_chat_origin():
    chat_service = _RecordingChatSessionService()
    request = AskAiRequest(
        query="Summarize this document",
        session_id="session_doc",
        selected_context={
            "action": "replace",
            "mode": "documents",
            "documents": {"ids": ["doc-1"]},
            "origin": "document_chat",
        },
    )

    _persist_successful_query_turn(
        container=SimpleNamespace(chat_session_service=chat_service),
        request=request,
        ce_body={
            "session_id": "session_doc",
            "request_id": "req-1",
            "active_tools": ["document_search"],
            "filters": {"document_ids": ["doc-1"]},
        },
        payload={"data": {"response": "Done.", "active_context": {"mode": "documents", "revision": 1}}},
        business_id="biz_1",
        user_id="user_1",
    )

    assert chat_service.calls[0]["document_id"] == "doc-1"
    assert chat_service.calls[0]["surface"] == "document_chat"
