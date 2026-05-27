from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.owner_workspace.chat_sessions import routes as session_routes


class FakeChatSessionService:
    def __init__(self):
        self.calls = []

    def list_sessions(self, business_id, user_id, *, document_id=None, include_record_scoped=False, limit=20, page=1):
        self.calls.append((
            "list_sessions",
            business_id,
            user_id,
            document_id or None,
            include_record_scoped,
            limit,
            page,
        ))
        return {
            "sessions": [
                {
                    "session_id": "session_1",
                    "title": "Chat One",
                    "message_count": 2,
                    "last_message_preview": "Hello",
                    "created_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 5, 10, 1, tzinfo=timezone.utc),
                    "document_id": None,
                },
            ],
            "total": 1,
        }

    def get_session(self, session_id, business_id, user_id):
        self.calls.append(("get_session", session_id, business_id, user_id))
        if session_id == "session_found":
            return {
                "session_id": session_id,
                "title": "Active",
                "messages": [
                    {
                        "id": "m1",
                        "role": "user",
                        "content": "hello",
                        "timestamp": datetime(2026, 5, 10, tzinfo=timezone.utc),
                    },
                ],
                "created_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
                "document_id": None,
            }
        if session_id == "session_missing":
            return None
        if session_id == "doc_chat_abc123":
            return None
        return None

    def create_session(self, business_id, user_id, title="New Chat"):
        self.calls.append(("create_session", business_id, user_id, title))
        return {
            "id": "new_1",
            "title": title,
            "messages": [],
            "created_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
        }

    def cleanup_empty_sessions(self, *, max_delete=500, older_than_hours=24, business_id=None):
        self.calls.append(("cleanup_empty_sessions", max_delete, older_than_hours, business_id))
        return {
            "deleted_count": 1,
            "affected_business_count": 1,
            "duration_ms": 12,
            "max_delete": max_delete,
            "older_than_hours": older_than_hours,
        }

    def empty_document_session(self, session_id, business_id):
        self.calls.append(("empty_document_session", session_id, business_id))
        if session_id == "doc_chat_abc123":
            return {
                "id": session_id,
                "title": "Document chat",
                "messages": [],
                "created_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
                "document_id": "doc_1",
            }
        return None

    def empty_scoped_session(self, session_id):
        self.calls.append(("empty_scoped_session", session_id))
        if session_id == "record_chat_legal_matter_matter123":
            return {
                "id": session_id,
                "title": "Scoped chat",
                "messages": [],
                "created_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
                "document_id": None,
            }
        return None

    def save_session(
        self,
        session_id,
        business_id,
        user_id,
        *,
        title,
        messages,
        created_at,
        document_id=None,
    ):
        self.calls.append(("save_session", session_id, title, len(messages), bool(document_id)))
        return {
            "id": session_id,
            "title": title,
            "messages": [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "timestamp": m.timestamp,
                }
                for m in messages
            ],
            "created_at": created_at,
            "updated_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
        }

    def delete_session(self, session_id, business_id, user_id):
        self.calls.append(("delete_session", session_id))
        return session_id != "missing"

    def sync_sessions(self, business_id, user_id, sessions):
        self.calls.append(("sync_sessions", business_id, user_id, len(sessions)))
        return len(sessions)


def _build_client(service):
    app = FastAPI()
    app.include_router(session_routes.router)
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
    app.dependency_overrides[session_routes.get_chat_session_service] = lambda: service
    return TestClient(app)


def test_list_sessions_converts_payload_and_enforces_business_requirement():
    service = FakeChatSessionService()
    client = _build_client(service)

    response = client.get("/sessions", params={"limit": 5, "page": 2})

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["total"] == 1
    assert len(body["sessions"]) == 1
    assert body["sessions"][0]["id"] == "session_1"
    assert ("list_sessions", "biz_1", "user_1", None, False, 5, 2) in service.calls


def test_list_sessions_can_include_record_scoped_conversations():
    service = FakeChatSessionService()
    client = _build_client(service)

    response = client.get("/sessions", params={"include_record_scoped": "true"})

    assert response.status_code == 200
    assert ("list_sessions", "biz_1", "user_1", None, True, 20, 1) in service.calls


def test_get_session_returns_not_found_when_not_present_and_no_fallback_session():
    service = FakeChatSessionService()
    client = _build_client(service)
    response = client.get("/sessions/session_missing")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "NOT_FOUND"


def test_get_session_falls_back_to_empty_document_session_for_doc_chat_prefix():
    service = FakeChatSessionService()
    client = _build_client(service)

    response = client.get("/sessions/doc_chat_abc123")
    body = response.json()

    assert response.status_code == 200
    assert body["session"]["id"] == "doc_chat_abc123"
    assert body["session"]["document_id"] == "doc_1"


def test_get_session_can_return_empty_scoped_session_when_allowed():
    service = FakeChatSessionService()
    client = _build_client(service)

    response = client.get(
        "/sessions/record_chat_legal_matter_matter123",
        params={"allow_missing_scoped": True},
    )
    body = response.json()

    assert response.status_code == 200
    assert body["session"]["id"] == "record_chat_legal_matter_matter123"
    assert body["session"]["messages"] == []
    assert ("empty_scoped_session", "record_chat_legal_matter_matter123") in service.calls


def test_create_session_passes_title_to_service_and_returns_session():
    service = FakeChatSessionService()
    client = _build_client(service)

    response = client.post("/sessions", json={"title": "My Chat"})
    body = response.json()

    assert response.status_code == 201
    assert body["session"]["title"] == "My Chat"
    assert ("create_session", "biz_1", "user_1", "My Chat") in service.calls


def test_update_session_returns_updated_session():
    service = FakeChatSessionService()
    client = _build_client(service)

    response = client.put(
        "/sessions/session_1",
        json={
            "id": "session_1",
            "title": "Updated",
            "created_at": "2026-05-10T00:00:00Z",
            "updated_at": "2026-05-10T00:00:00Z",
            "messages": [
                {
                    "id": "m1",
                    "role": "user",
                    "content": "hello",
                    "timestamp": "2026-05-10T00:00:00Z",
                }
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["session"]["title"] == "Updated"


def test_delete_session_returns_not_found_when_missing():
    service = FakeChatSessionService()
    client = _build_client(service)
    response = client.delete("/sessions/missing")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "NOT_FOUND"


def test_delete_session_removes_existing_session():
    service = FakeChatSessionService()
    client = _build_client(service)
    response = client.delete("/sessions/session_1")

    assert response.status_code == 200
    assert response.json()["message"] == "Session deleted"


def test_sync_sessions_calls_service_with_payload_count():
    service = FakeChatSessionService()
    client = _build_client(service)

    response = client.post(
        "/sessions/sync",
        json=[
            {
                "id": "front_1",
                "title": "Recovered",
                "created_at": "2026-05-10T00:00:00Z",
                "updated_at": "2026-05-10T00:00:00Z",
                "messages": [
                    {
                        "id": "m1",
                        "role": "user",
                        "content": "hello",
                        "timestamp": "2026-05-10T00:00:00Z",
                    }
                ],
            }
        ],
    )

    assert response.status_code == 200
    assert response.json()["synced_count"] == 1
    assert ("sync_sessions", "biz_1", "user_1", 1) in service.calls


def test_cleanup_empty_sessions_accepts_admin_context_and_bounds_inputs():
    service = FakeChatSessionService()
    client = _build_client(service)

    response = client.delete("/sessions/cleanup", params={"max_delete": 3, "older_than_hours": 12})
    body = response.json()

    assert response.status_code == 200
    assert body["deleted_count"] == 1
    assert ("cleanup_empty_sessions", 3, 12, None) in service.calls
