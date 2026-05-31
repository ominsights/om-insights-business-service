"""Fakes for Ask AI proxy and scope unit tests."""

from __future__ import annotations

from copy import deepcopy
from time import time
from types import SimpleNamespace

from adapters.context_engine_adapter import ContextEngineHttpResult
from services.ask_ai.dependencies import AskAiDependencies
from services.ask_ai.record_context import RECORD_CONTEXT_VERSION
from services.ask_ai.types import AskAiIdentity
from services.chat_sessions.ports import (
    ChatSessionClientSessionRequiredError,
    ChatSessionInFlightError,
    ChatSessionNotFoundError,
)
from services.context_engine.errors import ContextEngineTimeoutError


class BusinessRepo:
    def get_by_id(self, business_id):
        return SimpleNamespace(business_id=business_id, domain="legal", plan="free")


class DocumentRepo:
    def __init__(self, docs=None, project_docs=None):
        self.docs = docs or {}
        self.project_docs = project_docs or {}

    def find_by_ids(self, business_id, document_ids):
        del business_id
        return [
            {"document_id": document_id, "filename": self.docs[document_id]}
            for document_id in document_ids
            if document_id in self.docs
        ]

    def search_by_filename(self, business_id, filename, limit=5):
        del business_id, filename, limit
        return []

    def find_by_project(self, project_id, business_id):
        del business_id
        return self.project_docs.get(project_id, [])


class ProjectRepo:
    def __init__(self, projects=None):
        self.projects = projects or {}

    def find_by_id(self, project_id, business_id):
        del business_id
        return self.projects.get(project_id)


class KnowledgeBaseRepo:
    def __init__(self, entries=None):
        self.entries = entries or {}

    def find_active_by_ids(self, *, business_id, entry_ids):
        del business_id
        return [
            {"entry_id": entry_id, "title": self.entries[entry_id]}
            for entry_id in entry_ids
            if entry_id in self.entries
        ]


class EntitlementService:
    def can_perform(self, **kwargs):
        return SimpleNamespace(allowed=True, current_plan="free")

    def resolve_effective_plan(self, *args, **kwargs):
        return ("free", None, None, None)


class RateLimitService:
    def check_and_increment(self, **kwargs):
        return SimpleNamespace(allowed=True)


class UsageService:
    def __init__(self):
        self.records = []

    def record_usage(self, **kwargs):
        self.records.append(kwargs)


class FailingContextEngine:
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


class NonJsonContextEngine:
    async def execute_query_proxy(self, payload, *, timeout_seconds, request_id=None):
        del payload, timeout_seconds, request_id
        return ContextEngineHttpResult(status_code=502, payload=None, text="<html>bad gateway</html>", headers={})


class RaisingContextEngine:
    async def execute_query_proxy(self, payload, *, timeout_seconds, request_id=None):
        del payload, timeout_seconds, request_id
        raise RuntimeError("CE connection failed")


class RecordingSuccessfulContextEngine:
    def __init__(self):
        self.payloads = []

    async def execute_query_proxy(self, payload, *, timeout_seconds, request_id=None):
        del timeout_seconds
        self.payloads.append(deepcopy(payload))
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


class RecordMemoryMissThenStoredContextEngine:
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


class TimeoutContextEngine:
    async def execute_query_proxy(self, payload, *, timeout_seconds, request_id=None):
        del payload, timeout_seconds, request_id
        raise ContextEngineTimeoutError()


class RecordingChatSessionService:
    def __init__(self):
        self.calls = []

    def record_query_turn(self, **kwargs):
        self.calls.append(kwargs)
        return {"persisted": True}


class QuerySessionService(RecordingChatSessionService):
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


class MissingQuerySessionService(QuerySessionService):
    def ensure_query_session(self, **kwargs):
        raise ChatSessionNotFoundError(kwargs.get("session_id"))


class MissingOnScopeUpdateSessionService(QuerySessionService):
    def update_session_scope(self, **kwargs):
        raise ChatSessionNotFoundError(kwargs.get("session_id"))


class BusyQuerySessionService(QuerySessionService):
    def acquire_query_lock(self, **kwargs):
        raise ChatSessionInFlightError(kwargs.get("session_id"))


class MissingClientSessionService(QuerySessionService):
    def ensure_query_session(self, **kwargs):
        raise ChatSessionClientSessionRequiredError("client_session_id required")


class DeletedDuringPersistenceService(QuerySessionService):
    def record_query_turn(self, **kwargs):
        self.calls.append(kwargs)
        return {"persisted": False, "reason": "session_missing"}


class ReleaseFailingQuerySessionService(QuerySessionService):
    def release_query_lock(self, **kwargs):
        self.lock_calls.append(("release_query_lock", kwargs))
        raise RuntimeError("mongo release failed")


class StoredRecordScopeSessionService(QuerySessionService):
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


def identity():
    return AskAiIdentity(
        business_id="biz_1",
        entitlement_user_id="user_1",
        ce_user_id="user_1",
        user_role="owner",
        user={"id": "user_1"},
    )


def ask_ai_dependencies(
    context_engine,
    chat_session_service,
    scope_context_builder=None,
    *,
    docs=None,
    entries=None,
    projects=None,
    project_docs=None,
    usage_service=None,
):
    return AskAiDependencies(
        business_repo=BusinessRepo(),
        document_repo=DocumentRepo(docs=docs, project_docs=project_docs),
        knowledge_base_repo=KnowledgeBaseRepo(entries=entries),
        project_repo=ProjectRepo(projects=projects),
        context_engine_adapter=context_engine,
        entitlement_service=EntitlementService(),
        rate_limit_service=RateLimitService(),
        usage_service=usage_service or UsageService(),
        chat_session_service=chat_session_service,
        scope_context_builder=scope_context_builder,
    )


def scope_dependencies(*, docs=None, entries=None, projects=None, project_docs=None):
    return SimpleNamespace(
        document_repo=DocumentRepo(docs=docs, project_docs=project_docs),
        knowledge_base_repo=KnowledgeBaseRepo(entries=entries),
        project_repo=ProjectRepo(projects=projects),
    )
