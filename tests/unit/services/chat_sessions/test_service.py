from datetime import datetime, timezone

import pytest
from pymongo.errors import DuplicateKeyError

from services.chat_sessions.chat_session_service import ChatSessionService
from services.chat_sessions.ports import (
    ChatSessionClientSessionRequiredError,
    ChatSessionInFlightError,
    ChatSessionNotFoundError,
)


class _NoopRepo:
    def __init__(self):
        self.calls = []
        self.created_docs = []

    def list_lightweight(self, *args, **kwargs):
        self.calls.append(("list_lightweight", args, kwargs))
        return (
            [
                {
                    "id": "s1",
                    "title": "One",
                    "created_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
                    "updated_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
                    "message_count": 2,
                    "last_message_preview": "hi",
                },
            ],
            1,
        )

    def get_by_id(self, session_id, business_id, user_id):
        self.calls.append(("get_by_id", session_id, business_id, user_id))
        if session_id in {"missing", "unknown_session"}:
            return None
        return {
            "session_id": session_id,
            "title": "Loaded",
            "messages": [
                {
                    "id": "m1",
                    "role": "user",
                    "content": "hello",
                    "timestamp": datetime(2026, 5, 1, 1, tzinfo=timezone.utc),
                    "tools_used": ["tool_1"],
                }
            ],
            "document_id": "doc_1",
            "created_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
        }

    def create(self, doc):
        self.created_docs.append(doc)
        self.calls.append(("create", doc["session_id"]))

    def get_by_client_session_id(self, client_session_id, business_id, user_id):
        self.calls.append(("get_by_client_session_id", client_session_id, business_id, user_id))
        return None

    def append_messages_once(self, **kwargs):
        self.calls.append(("append_messages_once", kwargs))
        return True

    def update_session_scope(self, **kwargs):
        self.calls.append(("update_session_scope", kwargs))
        return kwargs["session_id"] != "missing"

    def acquire_query_lock(self, **kwargs):
        self.calls.append(("acquire_query_lock", kwargs))
        return kwargs["session_id"] not in {"busy", "unknown_session"}

    def release_query_lock(self, **kwargs):
        self.calls.append(("release_query_lock", kwargs))
        return True

    def update_title(self, **kwargs):
        self.calls.append(("update_title", kwargs))
        if kwargs["session_id"] == "missing":
            return None
        return {
            "session_id": kwargs["session_id"],
            "title": kwargs["title"],
            "messages": [],
            "created_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
            "updated_at": kwargs["updated_at"],
        }

    def find_empty_sessions_for_cleanup(self, cutoff, max_delete, business_id=None):
        self.calls.append(("find_empty_sessions_for_cleanup", cutoff, max_delete, business_id))
        return [
            {"_id": "id1", "business_id": "biz_1"},
            {"_id": "id2", "business_id": "biz_2"},
            {"_id": "id3", "business_id": "biz_1"},
        ]

    def delete_sessions_by_ids(self, object_ids):
        self.calls.append(("delete_sessions_by_ids", tuple(object_ids)))
        return 2

    def find_existing_by_id(self, *_args, **_kwargs):
        return True


def test_list_sessions_applies_paging_and_delegates():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    result = service.list_sessions("biz", "u1", limit=10, page=2)

    assert result["total"] == 1
    assert result["sessions"][0]["id"] == "s1"
    assert repo.calls[0][0] == "list_lightweight"
    assert repo.calls[0][2]["skip"] == 10


def test_get_session_converts_messages_and_defaults():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    result = service.get_session("sess_1", "biz", "u1")

    assert result["id"] == "sess_1"
    assert result["title"] == "Loaded"
    assert result["messages"][0]["id"] == "m1"
    assert result["messages"][0]["tools_used"] == ["tool_1"]
    assert result["document_id"] is None


def test_get_session_keeps_document_id_only_for_document_chat_surface():
    class _DocumentChatRepo(_NoopRepo):
        def get_by_id(self, session_id, business_id, user_id):
            doc = super().get_by_id(session_id, business_id, user_id)
            if doc:
                doc["surface"] = "document_chat"
            return doc

    service = ChatSessionService(_DocumentChatRepo())

    result = service.get_session("sess_1", "biz", "u1")

    assert result["document_id"] == "doc_1"
    assert result["surface"] == "document_chat"


def test_get_session_returns_none_for_missing():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    assert service.get_session("missing", "biz", "u1") is None


def test_create_session_generates_id_and_persists():
    repo = _NoopRepo()
    service = ChatSessionService(repo)
    result = service.create_session("biz", "user_1", title="Hello")

    assert result["title"] == "Hello"
    assert result["messages"] == []
    assert result["id"].startswith("session_")


def test_create_session_clears_document_id_for_main_ask_ai_surface():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    result = service.create_session("biz", "user_1", title="Main", surface="ask_ai", document_id="doc_1")

    assert result["surface"] == "ask_ai"
    assert result["document_id"] is None
    assert repo.created_docs[-1]["surface"] == "ask_ai"
    assert repo.created_docs[-1]["document_id"] is None


def test_ensure_query_session_maps_browser_local_client_id_to_canonical_session():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    result = service.ensure_query_session(
        business_id="biz",
        user_id="user_1",
        session_id=None,
        client_session_id="local_12345",
        first_query="What is next?",
    )

    assert result["id"].startswith("session_")
    assert repo.created_docs[-1]["session_id"] == result["id"]
    assert repo.created_docs[-1]["initial_client_session_id"] == "local_12345"
    assert not any(call[0] == "get_by_id" and call[1] == "local_12345" for call in repo.calls)


def test_ensure_query_session_resolves_duplicate_first_turn_client_session_race():
    class _DuplicateClientSessionRepo(_NoopRepo):
        def __init__(self):
            super().__init__()
            self.lookup_count = 0

        def create(self, doc):
            self.created_docs.append(doc)
            self.calls.append(("create", doc["session_id"]))
            raise DuplicateKeyError("duplicate initial_client_session_id")

        def get_by_client_session_id(self, client_session_id, business_id, user_id):
            self.calls.append(("get_by_client_session_id", client_session_id, business_id, user_id))
            self.lookup_count += 1
            if self.lookup_count == 1:
                return None
            return {
                "session_id": "session_existing",
                "title": "Existing",
                "messages": [],
                "business_id": business_id,
                "user_id": user_id,
                "initial_client_session_id": client_session_id,
                "created_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
            }

    repo = _DuplicateClientSessionRepo()
    service = ChatSessionService(repo)

    result = service.ensure_query_session(
        business_id="biz",
        user_id="user_1",
        session_id=None,
        client_session_id="local_race",
        first_query="What is next?",
    )

    assert result["id"] == "session_existing"
    assert result["title"] == "Existing"
    assert repo.calls[-1][0] == "get_by_client_session_id"


def test_ensure_query_session_rejects_unknown_canonical_session_id():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    with pytest.raises(ChatSessionNotFoundError):
        service.ensure_query_session(
            business_id="biz",
            user_id="user_1",
            session_id="unknown_session",
            client_session_id=None,
            first_query="Continue this chat",
        )

    assert repo.created_docs == []


def test_ensure_query_session_requires_client_session_id_for_first_turn():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    with pytest.raises(ChatSessionClientSessionRequiredError):
        service.ensure_query_session(
            business_id="biz",
            user_id="user_1",
            session_id=None,
            client_session_id=None,
            first_query="New chat without local id",
        )

    assert repo.created_docs == []


def test_update_session_scope_rejects_missing_session():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    with pytest.raises(ChatSessionNotFoundError):
        service.update_session_scope(
            session_id="missing",
            business_id="biz",
            user_id="user_1",
            session_scope={"mode": "general"},
        )


def test_acquire_query_lock_claims_free_session():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    lock = service.acquire_query_lock(session_id="sess_1", business_id="biz", user_id="user_1")

    assert lock["session_id"] == "sess_1"
    assert lock["lock_id"].startswith("query_lock_")
    assert repo.calls[-1][0] == "acquire_query_lock"


def test_acquire_query_lock_rejects_existing_inflight_query():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    with pytest.raises(ChatSessionInFlightError):
        service.acquire_query_lock(session_id="busy", business_id="biz", user_id="user_1")


def test_acquire_query_lock_reports_deleted_session_when_lock_cannot_be_claimed():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    with pytest.raises(ChatSessionNotFoundError):
        service.acquire_query_lock(session_id="unknown_session", business_id="biz", user_id="user_1")

    assert repo.calls[-2][0] == "acquire_query_lock"
    assert repo.calls[-1][0] == "get_by_id"


def test_release_query_lock_is_noop_without_full_lock_identity():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    service.release_query_lock(session_id="", business_id="biz", user_id="user_1", lock_id="lock-1")
    service.release_query_lock(session_id="sess_1", business_id="biz", user_id="user_1", lock_id="")

    assert not any(call[0] == "release_query_lock" for call in repo.calls)


def test_rename_session_updates_title_without_messages_payload():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    result = service.rename_session(
        "sess_1",
        "biz",
        "user_1",
        title=" Renamed Chat ",
    )

    assert result["id"] == "sess_1"
    assert result["title"] == "Renamed Chat"
    assert repo.calls[-1][0] == "update_title"
    assert repo.calls[-1][1]["title"] == "Renamed Chat"


def test_rename_session_returns_none_when_missing():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    assert service.rename_session("missing", "biz", "user_1", title="Nope") is None


def test_record_query_turn_rejects_without_session_or_payload():
    service = ChatSessionService(_NoopRepo())

    assert service.record_query_turn(
        session_id=None,
        business_id="biz",
        user_id="u",
        query="q",
        response_payload={"data": {}},
        request_id=None,
        trace_id=None,
        idempotency_key=None,
    ) == {"persisted": False, "reason": "missing_session_id"}

    assert service.record_query_turn(
        session_id="sess",
        business_id="biz",
        user_id="u",
        query="q",
        response_payload={"data": {}},
        request_id=None,
        trace_id=None,
        idempotency_key=None,
    ) == {"persisted": False, "reason": "missing_response_text"}


def test_record_query_turn_records_document_id_for_document_scoped_session():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    service.record_query_turn(
        session_id="session_doc",
        business_id="biz",
        user_id="u",
        query="What happened?",
        response_payload={
            "data": {
                "response": "Done.",
                "tools_used": [{"tool_slug": "doc_search"}, "search_tool"],
                "sources": ["s1"],
            }
        },
        request_id="req-1",
        trace_id="trace-1",
        idempotency_key="idem-1",
        selected_tools=["a", "b"],
        document_id="doc_1",
        surface="document_chat",
    )

    assert repo.calls[-1][0] == "append_messages_once"
    args = repo.calls[-1][1]
    assert args["business_id"] == "biz"
    assert args["user_id"] == "u"
    assert args["dedupe_key"] == "idem-1"
    assert args["document_id"] == "doc_1"
    assert args["surface"] == "document_chat"
    assert args["title_on_insert"] == "What happened?"
    assert args["messages"][0]["id"] == "req-1_user"
    assert args["messages"][1]["tools_used"] == ["doc_search", "search_tool"]


def test_record_query_turn_never_sets_document_surface_for_main_ask_ai():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    service.record_query_turn(
        session_id="session_main",
        business_id="biz",
        user_id="u",
        query="Summarize selected document",
        response_payload={"data": {"response": "Done."}},
        request_id="req-1",
        trace_id="trace-1",
        idempotency_key=None,
        document_id="doc_1",
        surface="ask_ai",
    )

    args = repo.calls[-1][1]
    assert args["document_id"] is None
    assert args["surface"] == "ask_ai"


def test_record_query_turn_reports_missing_session_without_claiming_persistence():
    class _MissingAppendRepo(_NoopRepo):
        def append_messages_once(self, **kwargs):
            self.calls.append(("append_messages_once", kwargs))
            return False

    repo = _MissingAppendRepo()
    service = ChatSessionService(repo)

    result = service.record_query_turn(
        session_id="deleted_session",
        business_id="biz",
        user_id="u",
        query="What happened?",
        response_payload={"data": {"response": "Done."}},
        request_id="req-1",
        trace_id="trace-1",
        idempotency_key="idem-1",
    )

    assert result == {"persisted": False, "reason": "session_missing"}
    assert repo.calls[-1][0] == "append_messages_once"


def test_cleanup_empty_sessions_calls_repo_and_returns_summary():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    result = service.cleanup_empty_sessions(max_delete=3, older_than_hours=2, business_id="biz_1")

    assert result["deleted_count"] == 2
    assert result["affected_business_count"] == 2
    assert result["max_delete"] == 3
    assert result["older_than_hours"] == 2
    assert result["duration_ms"] >= 0
