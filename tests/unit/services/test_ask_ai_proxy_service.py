from copy import deepcopy
from time import time
from types import SimpleNamespace

import pytest

from adapters.context_engine_adapter import ContextEngineHttpResult
from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.ask_ai_proxy_service import AskAiProxyService
from services.ask_ai.dependencies import AskAiDependencies
from services.ask_ai.persistence import _persist_successful_query_turn
from services.ask_ai.record_context import RECORD_CONTEXT_VERSION
from services.ask_ai.types import AskAiIdentity, AskAiProxyServiceError
from services.chat_sessions.ports import (
    ChatSessionClientSessionRequiredError,
    ChatSessionInFlightError,
    ChatSessionNotFoundError,
)
from services.context_engine.errors import ContextEngineTimeoutError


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


class _SuccessfulContextEngine:
    async def execute_query_proxy(self, payload, *, timeout_seconds, request_id=None):
        return ContextEngineHttpResult(
            status_code=200,
            payload={
                "success": True,
                "data": {
                    "response": "Done.",
                    "request_id": request_id or "req-1",
                    "trace_id": "trace-1",
                    "tools_used": [],
                    "sources": [],
                },
            },
            text="",
            headers={"x-trace-id": "ce-trace-1"},
        )


class _RecordMemoryMissThenStoredContextEngine:
    def __init__(self):
        self.payloads = []

    async def execute_query_proxy(self, payload, *, timeout_seconds, request_id=None):
        del timeout_seconds
        self.payloads.append(deepcopy(payload))
        memory_status = "stored" if payload.get("record_context") else "miss"
        return ContextEngineHttpResult(
            status_code=200,
            payload={
                "success": True,
                "data": {
                    "response": "Done.",
                    "request_id": request_id or "req-1",
                    "trace_id": "trace-1",
                    "tools_used": [],
                    "sources": [],
                    "context_strategy": {
                        "actual": {
                            "scope_mode": "record",
                            "record_context_hash": payload.get("metadata", {}).get("record_context_hash"),
                            "record_context_memory_status": memory_status,
                        }
                    },
                },
            },
            text="",
            headers={"x-trace-id": "ce-trace-1"},
        )


class _TimeoutContextEngine:
    async def execute_query_proxy(self, payload, *, timeout_seconds, request_id=None):
        del payload, timeout_seconds, request_id
        raise ContextEngineTimeoutError()


class _RecordingChatSessionService:
    def __init__(self):
        self.calls = []

    def record_query_turn(self, **kwargs):
        self.calls.append(kwargs)
        return {"persisted": True}


class _QuerySessionService(_RecordingChatSessionService):
    def __init__(self):
        super().__init__()
        self.lock_calls = []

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

    def acquire_query_lock(self, **kwargs):
        self.lock_calls.append(("acquire_query_lock", kwargs))
        return {"session_id": kwargs["session_id"], "lock_id": "lock-1"}

    def release_query_lock(self, **kwargs):
        self.lock_calls.append(("release_query_lock", kwargs))


class _MissingQuerySessionService(_QuerySessionService):
    def ensure_query_session(self, **kwargs):
        raise ChatSessionNotFoundError(kwargs.get("session_id"))


class _BusyQuerySessionService(_QuerySessionService):
    def acquire_query_lock(self, **kwargs):
        raise ChatSessionInFlightError(kwargs.get("session_id"))


class _MissingClientSessionService(_QuerySessionService):
    def ensure_query_session(self, **kwargs):
        raise ChatSessionClientSessionRequiredError("client_session_id required")


class _DeletedDuringPersistenceService(_QuerySessionService):
    def record_query_turn(self, **kwargs):
        self.calls.append(kwargs)
        return {"persisted": False, "reason": "session_missing"}


class _ReleaseFailingQuerySessionService(_QuerySessionService):
    def release_query_lock(self, **kwargs):
        self.lock_calls.append(("release_query_lock", kwargs))
        raise RuntimeError("mongo release failed")


class _StoredRecordScopeSessionService(_QuerySessionService):
    def __init__(self):
        super().__init__()
        self.scope_updates = []

    def ensure_query_session(self, **kwargs):
        return {
            "id": "session_canonical",
            "active_context": {
                "mode": "record",
                "documents": {"ids": [], "labels": []},
                "record": {
                    "domain": "legal",
                    "kind": "matter",
                    "id": "matter-1",
                    "label": "Matter 1",
                    "linked_document_count": 1,
                    "record_context_hash": "hash-123",
                    "record_context_version": RECORD_CONTEXT_VERSION,
                    "record_context_revision": 0,
                    "record_context_cached_at": int(time()),
                    "record_context_source_types": ["record_details"],
                    "record_document_ids": ["doc-a"],
                },
                "knowledge": {"entry_ids": [], "labels": []},
                "origin": None,
                "revision": 0,
            },
        }

    def update_session_scope(self, **kwargs):
        self.scope_updates.append(kwargs["session_scope"])
        return kwargs["session_scope"]


def _identity():
    return AskAiIdentity(
        business_id="biz_1",
        entitlement_user_id="user_1",
        ce_user_id="user_1",
        user_role="owner",
        user={"id": "user_1"},
    )


def _dependencies(context_engine, chat_session_service, scope_context_builder=None):
    return AskAiDependencies(
        business_repo=_BusinessRepo(),
        document_repo=_DocumentRepo(),
        project_repo=_ProjectRepo(),
        context_engine_adapter=context_engine,
        entitlement_service=_EntitlementService(),
        rate_limit_service=_RateLimitService(),
        usage_service=_UsageService(),
        chat_session_service=chat_session_service,
        scope_context_builder=scope_context_builder,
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
    chat_service = service.dependencies.chat_session_service
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_rejects_missing_canonical_session_before_ce_call():
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), _MissingQuerySessionService()),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Continue", session_id="deleted_session"),
            identity=_identity(),
        )

    assert exc.value.status_code == 404
    assert exc.value.detail["code"] == "SESSION_NOT_FOUND"
    assert exc.value.detail["session_id"] == "deleted_session"


@pytest.mark.asyncio
async def test_execute_query_rejects_concurrent_query_for_same_session():
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), _BusyQuerySessionService()),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Second", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "SESSION_QUERY_IN_FLIGHT"
    assert exc.value.detail["session_id"] == "session_canonical"


@pytest.mark.asyncio
async def test_execute_query_requires_client_session_id_for_first_turn_session_create():
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), _MissingClientSessionService()),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Start without local id"),
            identity=_identity(),
        )

    assert exc.value.status_code == 400
    assert exc.value.detail["code"] == "CLIENT_SESSION_ID_REQUIRED"


@pytest.mark.asyncio
async def test_execute_query_returns_session_deleted_when_persistence_finds_missing_session():
    chat_service = _DeletedDuringPersistenceService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), chat_service),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Slow answer", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 410
    assert exc.value.detail["code"] == "SESSION_DELETED"
    assert exc.value.detail["session_id"] == "session_canonical"
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_lock_release_failure_does_not_mask_success():
    chat_service = _ReleaseFailingQuerySessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_SuccessfulContextEngine(), chat_service),
    )

    result = await service.execute_query(
        request=AskAiRequest(query="Successful answer", session_id="session_canonical"),
        identity=_identity(),
    )

    assert result.status_code == 200
    assert result.content["data"]["response"] == "Done."
    assert chat_service.calls
    assert chat_service.lock_calls[-1][0] == "release_query_lock"


@pytest.mark.asyncio
async def test_execute_query_invalidates_record_memory_when_ce_hot_packet_misses():
    context_engine = _RecordMemoryMissThenStoredContextEngine()
    chat_service = _StoredRecordScopeSessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(
            context_engine,
            chat_service,
            scope_context_builder=lambda **kwargs: {
                "document_ids": ["doc-a"],
                "source_blocks": [
                    {
                        "source_type": "record_details",
                        "label": "Matter details",
                        "content": "Rebuilt matter details from Business Service.",
                        "count": 1,
                    }
                ],
                "source_coverage": {"linked_document_count": 1},
                "record": {"label": "Matter 1"},
            },
        ),
    )

    result = await service.execute_query(
        request=AskAiRequest(query="Explain that again", session_id="session_canonical"),
        identity=_identity(),
    )

    assert context_engine.payloads[0]["metadata"]["record_context_source"] == "stored_session_scope"
    assert "record_context" not in context_engine.payloads[0]
    assert context_engine.payloads[1]["metadata"]["record_context_source"] == "request_payload"
    assert context_engine.payloads[1]["record_context"]["source_blocks"][0]["content"] == (
        "Rebuilt matter details from Business Service."
    )
    record = result.content["data"]["active_context"]["record"]
    assert record["kind"] == "matter"
    assert record["record_context_hash"]
    assert record["record_context_version"] == RECORD_CONTEXT_VERSION
    assert "record_context_hash" not in chat_service.scope_updates[1]["record"]
    assert chat_service.scope_updates[-1]["record"] == record


@pytest.mark.asyncio
async def test_execute_query_clears_record_memory_on_ce_timeout():
    chat_service = _StoredRecordScopeSessionService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=_dependencies(_TimeoutContextEngine(), chat_service),
    )

    with pytest.raises(AskAiProxyServiceError) as exc:
        await service.execute_query(
            request=AskAiRequest(query="Explain that again", session_id="session_canonical"),
            identity=_identity(),
        )

    assert exc.value.status_code == 504
    assert exc.value.detail["code"] == "CE_TIMEOUT"
    assert "record_context_hash" not in exc.value.detail["active_context"]["record"]
    assert "record_context_hash" not in chat_service.scope_updates[-1]["record"]


@pytest.mark.asyncio
async def test_execute_query_empty_record_usage_is_not_document_scoped():
    usage_service = _UsageService()
    service = AskAiProxyService(
        settings=SimpleNamespace(effective_context_engine_query_timeout_seconds=45),
        dependencies=AskAiDependencies(
            business_repo=_BusinessRepo(),
            document_repo=_DocumentRepo(),
            project_repo=_ProjectRepo(),
            context_engine_adapter=_SuccessfulContextEngine(),
            entitlement_service=_EntitlementService(),
            rate_limit_service=_RateLimitService(),
            usage_service=usage_service,
            chat_session_service=_QuerySessionService(),
            scope_context_builder=lambda **kwargs: {
                "document_ids": [],
                "source_blocks": [],
                "source_coverage": {"linked_document_count": 0},
                "record": {"label": "Matter 1"},
            },
        ),
    )

    result = await service.execute_query(
        request=AskAiRequest(
            query="What is this matter about?",
            client_session_id="local_1",
            selected_context={
                "action": "replace",
                "mode": "record",
                "record": {"domain": "legal", "kind": "matter", "id": "matter-1"},
            },
        ),
        identity=_identity(),
    )

    assert result.status_code == 200
    assert result.content["data"]["active_context"]["mode"] == "record"
    assert usage_service.records[-1]["metadata"]["record_scoped"] is True
    assert usage_service.records[-1]["metadata"]["document_scoped"] is False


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
        dependencies=SimpleNamespace(chat_session_service=chat_service),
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
        dependencies=SimpleNamespace(chat_session_service=chat_service),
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
