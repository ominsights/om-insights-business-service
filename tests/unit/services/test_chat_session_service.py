from datetime import datetime, timezone

from services.chat_sessions.chat_session_service import (
    ChatSessionService,
    _filter_loading_messages,
    _message_to_doc,
    _normalize_tool_names,
    _preview_from_messages,
    _title_from_query,
)


class _NoopRepo:
    def __init__(self):
        self.calls = []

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
        if session_id == "missing":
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
        self.calls.append(("create", doc["session_id"]))

    def upsert(self, **kwargs):
        self.calls.append(("upsert", kwargs))

    def append_messages_once(self, **kwargs):
        self.calls.append(("append_messages_once", kwargs))

    def find_existing_ids(self, session_ids, business_id, user_id):
        self.calls.append(("find_existing_ids", tuple(session_ids), business_id, user_id))
        return {"keep", "other"}

    def insert_many(self, docs):
        self.calls.append(("insert_many", len(docs), tuple(d["session_id"] for d in docs)))
        return len(docs)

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


class _DocRepo:
    def __init__(self, found=True):
        self.found = found
        self.calls = []

    def find_by_id(self, document_id, business_id):
        self.calls.append(("find_by_id", document_id, business_id))
        if self.found:
            return {"document_id": document_id}
        return None


class _Message:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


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
    assert result["document_id"] == "doc_1"


def test_get_session_returns_none_for_missing():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    assert service.get_session("missing", "biz", "u1") is None


def test_empty_document_session_requires_prefix_and_document():
    service = ChatSessionService(_NoopRepo())
    assert service.empty_document_session("session_1", "biz") is None

    service = ChatSessionService(_NoopRepo(), _DocRepo(found=False))
    assert service.empty_document_session("doc_chat_123", "biz_1") is None

    service = ChatSessionService(_NoopRepo(), _DocRepo(found=True))
    doc_session = service.empty_document_session("doc_chat_123", "biz_1")
    assert doc_session["id"] == "doc_chat_123"
    assert doc_session["document_id"] == "123"


def test_create_session_generates_id_and_persists():
    repo = _NoopRepo()
    service = ChatSessionService(repo)
    result = service.create_session("biz", "user_1", title="Hello")

    assert result["title"] == "Hello"
    assert result["messages"] == []
    assert result["id"].startswith("session_")


def test_save_session_filters_is_loading_and_uses_document_id():
    repo = _NoopRepo()
    service = ChatSessionService(repo)
    created = datetime(2026, 5, 1, tzinfo=timezone.utc)
    message_objs = [
        _Message(id="m1", role="user", content="keep", timestamp=created, isLoading=True),
        {"id": "m2", "role": "assistant", "content": "persist", "timestamp": created, "isLoading": False},
    ]

    result = service.save_session(
        "sess_1", "biz", "user_1", title="T", messages=message_objs, created_at=created, document_id="doc_1"
    )

    assert result["id"] == "sess_1"
    assert result["title"] == "T"
    assert len(result["messages"]) == 1
    assert result["messages"][0]["id"] == "m2"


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


def test_record_query_turn_records_messages_for_doc_chat_session():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    service.record_query_turn(
        session_id="doc_chat_abc",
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
    )

    assert repo.calls[-1][0] == "append_messages_once"
    args = repo.calls[-1][1]
    assert args["business_id"] == "biz"
    assert args["user_id"] == "u"
    assert args["dedupe_key"] == "idem-1"
    assert args["document_id"] == "doc_1"
    assert args["title_on_insert"] == "What happened?"
    assert args["messages"][0]["id"] == "req-1_user"
    assert args["messages"][1]["tools_used"] == ["doc_search", "search_tool"]


def test_sync_sessions_skips_existing_and_inserts_new_records():
    repo = _NoopRepo()

    service = ChatSessionService(repo)
    sessions = [
        {
            "id": "keep",
            "title": "Keep",
            "created_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
            "messages": [],
        },
        {
            "id": "new_1",
            "title": "New",
            "created_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 5, 1, tzinfo=timezone.utc),
            "messages": [
                {"id": "m1", "role": "user", "content": "hi", "timestamp": datetime(2026, 5, 1, tzinfo=timezone.utc)}
            ],
        },
    ]

    synced = service.sync_sessions("biz", "u", sessions)

    assert synced == 1
    assert repo.calls[0][0] == "find_existing_ids"
    assert repo.calls[0][1] == ("keep", "new_1")
    assert repo.calls[1][0] == "insert_many"


def test_cleanup_empty_sessions_calls_repo_and_returns_summary():
    repo = _NoopRepo()
    service = ChatSessionService(repo)

    result = service.cleanup_empty_sessions(max_delete=3, older_than_hours=2, business_id="biz_1")

    assert result["deleted_count"] == 2
    assert result["affected_business_count"] == 2
    assert result["max_delete"] == 3
    assert result["older_than_hours"] == 2
    assert result["duration_ms"] >= 0


def test_helper_title_from_query_truncates_and_defaults():
    assert _title_from_query("") == "New Chat"
    assert _title_from_query("a" * 40) == ("a" * 30) + "..."


def test_helper_filter_loading_messages():
    messages = [{"id": "a", "isLoading": True}, {"id": "b", "isLoading": False}, {"id": "c"}]
    assert _filter_loading_messages(messages) == [{"id": "b", "isLoading": False}, {"id": "c"}]


def test_helper_message_to_doc_strips_loading_and_passes_values():
    msg = {
        "id": "m1",
        "role": "user",
        "content": "x",
        "isLoading": True,
        "timestamp": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    assert "isLoading" not in _message_to_doc(msg)


def test_helper_normalize_tool_names_handles_various_shapes():
    assert _normalize_tool_names(["a", {"tool_slug": "x"}, {"slug": "y"}, {"tool_name": "z"}, {"name": "k"}]) == [
        "a",
        "x",
        "y",
        "z",
        "k",
    ]


def test_helper_preview_from_messages_uses_last_nonempty():
    msgs = [{"content": ""}, {"content": "  "}, {"content": "final"}]
    assert _preview_from_messages(msgs) == "final"
