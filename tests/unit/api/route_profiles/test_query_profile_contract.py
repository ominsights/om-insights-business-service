from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from api.v1.owner_workspace import dependencies as owner_dependencies
from api.v1.owner_workspace.ask_ai import routes as ask_ai_routes
from api.v1.owner_workspace.chat_sessions import routes as session_routes
from app_bootstrap.factory import create_app
from services.ask_ai.types import AskAiProxyResult


class FakeAskAiProxyService:
    def __init__(self):
        self.query_calls = []
        self.summary_calls = []

    async def execute_query(self, *, request, identity):
        self.query_calls.append({"request": request, "identity": identity})
        return AskAiProxyResult(
            status_code=202,
            content={"success": True, "data": {"response": "profile query ok"}},
            headers={"X-Query-Profile": "query"},
        )

    async def get_session_summary(self, *, session_id, identity):
        self.summary_calls.append({"session_id": session_id, "identity": identity})
        return AskAiProxyResult(
            status_code=200,
            content={"success": True, "data": {"summary": {"session_id": session_id}}},
            headers={"X-Query-Profile": "summary"},
        )


class FakeChatSessionService:
    def __init__(self):
        self.calls = []

    def list_sessions(self, business_id, user_id, *, document_id=None, limit=20, page=1):
        self.calls.append(("list_sessions", business_id, user_id, document_id, limit, page))
        return {
            "sessions": [
                {
                    "session_id": "session_1",
                    "title": "Query Session",
                    "message_count": 1,
                    "last_message_preview": "hello",
                    "created_at": datetime(2026, 5, 31, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 5, 31, 1, tzinfo=timezone.utc),
                    "document_id": None,
                    "active_context": {"mode": "general"},
                    "scope_revision": 0,
                    "surface": "ask_ai",
                }
            ],
            "total": 1,
        }

    def get_session(self, session_id, business_id, user_id):
        self.calls.append(("get_session", session_id, business_id, user_id))
        return None

    def create_session(self, business_id, user_id, title="New Chat"):
        self.calls.append(("create_session", business_id, user_id, title))
        return {
            "id": "session_new",
            "title": title,
            "messages": [],
            "created_at": datetime(2026, 5, 31, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 5, 31, tzinfo=timezone.utc),
        }

    def cleanup_empty_sessions(self, *, max_delete=500, older_than_hours=24, business_id=None):
        self.calls.append(("cleanup_empty_sessions", max_delete, older_than_hours, business_id))
        return {
            "deleted_count": 0,
            "affected_business_count": 0,
            "duration_ms": 1,
            "max_delete": max_delete,
            "older_than_hours": older_than_hours,
        }

    def rename_session(self, session_id, business_id, user_id, *, title):
        self.calls.append(("rename_session", session_id, business_id, user_id, title))
        return {
            "id": session_id,
            "title": title,
            "messages": [],
            "created_at": datetime(2026, 5, 31, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 5, 31, tzinfo=timezone.utc),
            "document_id": None,
            "surface": "ask_ai",
        }

    def delete_session(self, session_id, business_id, user_id):
        self.calls.append(("delete_session", session_id, business_id, user_id))
        return True


def _client():
    app = create_app(route_profile="query")
    ask_ai_service = FakeAskAiProxyService()
    chat_service = FakeChatSessionService()
    app.dependency_overrides[owner_dependencies.get_business_owner] = lambda: owner_dependencies.BusinessOwnerContext(
        business_id="biz_1",
        user_id="user_1",
        user_role="owner",
        user={"sub": "user_1", "business_id": "biz_1", "role": "owner"},
    )
    app.dependency_overrides[ask_ai_routes.get_ask_ai_proxy_service] = lambda: ask_ai_service
    app.dependency_overrides[session_routes.get_current_user] = lambda: {
        "sub": "user_1",
        "business_id": "biz_1",
        "role": "owner",
    }
    app.dependency_overrides[session_routes.get_current_admin] = lambda: {
        "sub": "admin_1",
        "role": "admin",
        "business_id": "biz_admin",
    }
    app.dependency_overrides[session_routes.get_chat_session_service] = lambda: chat_service
    return TestClient(app), ask_ai_service, chat_service


def test_query_profile_executes_ask_ai_route_through_service():
    client, ask_ai_service, _ = _client()

    response = client.post("/v1/query", json={"query": "hello", "client_session_id": "local_1"})

    assert response.status_code == 202
    assert response.headers["x-query-profile"] == "query"
    assert response.json() == {"success": True, "data": {"response": "profile query ok"}}
    assert ask_ai_service.query_calls[0]["identity"].business_id == "biz_1"
    assert ask_ai_service.query_calls[0]["request"].query == "hello"


def test_query_profile_executes_session_summary_route_through_service():
    client, ask_ai_service, _ = _client()

    response = client.get("/v1/query/session/session_1/summary")

    assert response.status_code == 200
    assert response.json()["data"]["summary"]["session_id"] == "session_1"
    assert ask_ai_service.summary_calls[0]["session_id"] == "session_1"


def test_query_profile_executes_chat_session_list_route():
    client, _, chat_service = _client()

    response = client.get("/v1/sessions", params={"limit": 5, "page": 1})

    assert response.status_code == 200
    assert response.json()["sessions"][0]["id"] == "session_1"
    assert ("list_sessions", "biz_1", "user_1", None, 5, 1) in chat_service.calls


def test_query_profile_rejects_legacy_browser_query_fields():
    client, _, _ = _client()

    response = client.post(
        "/v1/query",
        json={"query": "hello", "client_session_id": "local_1", "metadata": {"workspace_search_intent": True}},
    )

    assert response.status_code == 422


def test_query_profile_excludes_core_and_legal_routes():
    client, _, _ = _client()

    assert client.get("/v1/auth/me").status_code == 404
    assert client.get("/v1/businesses/me/verticals/legal/matters").status_code == 404
