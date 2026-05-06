from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.business_mode import guards
from api.v1.business_mode.enums import ActionKey, PlanCode
from api.v1.business_mode.models import EntitlementDecision, RateLimitDecision
from api.v1.business_mode.plan_service import PlanService
from api.v1.business_mode.usage_service import UsageService
from api.v1.user import query_routes

from .fakes import FakeUsageRepo


class FakeBusinessRepo:
    def get_by_id(self, business_id: str):
        return SimpleNamespace(business_id=business_id, domain="general", plan="free")


class FakeDocumentRepo:
    def search_by_filename(self, business_id: str, filename: str, limit: int = 5):
        return []


class FakeEntitlementService:
    def can_perform(self, *, action_key: str, **kwargs: Any) -> EntitlementDecision:
        return EntitlementDecision(
            allowed=True,
            action_key=ActionKey(action_key),
            reason="allowed",
            current_plan=PlanCode.FREE,
            used=0,
            limit=100,
        )

    def resolve_effective_plan(self, business_id: str, *, user_id: str | None = None, legacy_plan: str | None = None):
        return PlanCode.FREE, None, None, None


class FakeRateLimitService:
    def check_and_increment(self, **kwargs: Any) -> RateLimitDecision:
        return RateLimitDecision(
            allowed=True,
            scope="query:daily",
            limit=100,
            used=1,
            retry_after_seconds=0,
            current_plan=PlanCode.FREE,
        )


class FakeResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]):
        self.status_code = status_code
        self._payload = payload
        self.headers = {"X-Trace-ID": "trace_1"}
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def _build_query_client(monkeypatch, ce_result: FakeResponse | Exception):
    usage_repo = FakeUsageRepo()
    bundle = SimpleNamespace(
        entitlement_service=FakeEntitlementService(),
        rate_limit_service=FakeRateLimitService(),
        usage_service=UsageService(usage_repo, PlanService()),
    )
    calls: list[dict[str, Any]] = []

    class FakeAsyncClient:
        def __init__(self, timeout: float):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, *, json: dict[str, Any], headers: dict[str, str]):
            calls.append({"url": url, "json": json, "headers": headers, "timeout": self.timeout})
            if isinstance(ce_result, Exception):
                raise ce_result
            return ce_result

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(query_routes, "get_container", lambda: SimpleNamespace(
        business_repo=FakeBusinessRepo(),
        document_repo=FakeDocumentRepo(),
    ))
    monkeypatch.setattr(query_routes, "get_settings", lambda: SimpleNamespace(
        context_engine_url="http://context-engine.local",
        context_engine_auth_headers={"X-Internal-Key": "test"},
        context_engine_query_timeout_seconds=3.0,
    ))
    monkeypatch.setattr(query_routes, "get_business_mode_bundle", lambda: bundle)
    monkeypatch.setattr(guards, "get_business_mode_bundle", lambda: bundle)

    app = FastAPI()
    app.include_router(query_routes.router)
    app.dependency_overrides[query_routes.get_current_user] = lambda: {
        "business_id": "biz_1",
        "sub": "user_1",
        "role": "owner",
    }
    return TestClient(app), usage_repo, calls


def test_successful_query_records_usage_for_normal_conversation(monkeypatch):
    client, usage_repo, calls = _build_query_client(
        monkeypatch,
        FakeResponse(
            200,
            {
                "success": True,
                "data": {
                    "answer": "Hello.",
                    "sources": [],
                    "tools_used": [],
                    "execution_warnings": [],
                },
            },
        ),
    )

    response = client.post("/query", json={"query": "hello", "session_id": "sess_1", "request_id": "req_1"})

    assert response.status_code == 200
    assert len(usage_repo.events) == 1
    assert usage_repo.events[0]["action_key"] == ActionKey.QUERY.value
    assert usage_repo.events[0]["business_id"] == "biz_1"
    assert usage_repo.events[0]["user_id"] == "user_1"
    assert usage_repo.events[0]["metadata"] == {
        "request_id": "req_1",
        "session_id": "sess_1",
        "document_scoped": False,
    }
    assert calls[0]["json"]["business_id"] == "biz_1"
    assert calls[0]["json"]["tier"] == "free"


def test_successful_document_query_with_sources_records_usage(monkeypatch):
    client, usage_repo, _ = _build_query_client(
        monkeypatch,
        FakeResponse(
            200,
            {
                "success": True,
                "data": {
                    "answer": "The document says yes.",
                    "sources": [{"source_id": "doc_1", "label": "evidence.txt"}],
                    "tools_used": [{"tool_name": "document_search"}],
                    "execution_warnings": [],
                },
            },
        ),
    )

    response = client.post(
        "/query",
        json={
            "query": "what does the doc say?",
            "session_id": "doc_chat_doc_1",
            "request_id": "req_doc_1",
            "filters": {"document_id": "doc_1"},
        },
    )

    assert response.status_code == 200
    assert len(usage_repo.events) == 1
    assert usage_repo.events[0]["metadata"]["document_scoped"] is True
    assert usage_repo.summaries[("biz_1", usage_repo.events[0]["cycle_key"])]["counters"]["query"] == 1


def test_failed_context_engine_response_does_not_record_usage(monkeypatch):
    client, usage_repo, _ = _build_query_client(
        monkeypatch,
        FakeResponse(503, {"error": {"code": "CE_UNAVAILABLE", "message": "down"}}),
    )

    response = client.post("/query", json={"query": "hello", "session_id": "sess_1", "request_id": "req_1"})

    assert response.status_code == 503
    assert usage_repo.events == []


def test_context_engine_timeout_does_not_record_usage(monkeypatch):
    client, usage_repo, _ = _build_query_client(monkeypatch, httpx.TimeoutException("boom"))

    response = client.post("/query", json={"query": "hello", "session_id": "sess_1", "request_id": "req_1"})

    assert response.status_code == 504
    assert usage_repo.events == []
