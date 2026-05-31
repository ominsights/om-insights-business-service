from datetime import datetime, timedelta, timezone

from repositories.chat_sessions import ChatSessionRepository
from tests.unit.support.fakes.mongo import FakeMongo, FakeMongoCollection


def _mongo(rows=None):
    collection = FakeMongoCollection(rows=rows)
    return FakeMongo(collection_name="chat_sessions", collection=collection), collection


def test_ensure_indexes_called_during_init():
    client, collection = _mongo()
    ChatSessionRepository(client)

    index_calls = [call for call in collection.calls if call[0] == "create_index"]
    assert len(index_calls) == 6
    index_names = {call[2].get("name") for call in index_calls}
    assert index_names == {
        "idx_chat_sessions_owner_updated",
        "idx_chat_sessions_owner_session",
        "idx_chat_sessions_owner_document_updated",
        "idx_chat_sessions_owner_initial_client_session",
        "idx_chat_sessions_owner_scope_updated",
        "idx_chat_sessions_cleanup_eligibility",
    }
    owner_session_call = next(call for call in index_calls if call[2].get("name") == "idx_chat_sessions_owner_session")
    assert owner_session_call[2]["unique"] is True
    assert owner_session_call[2]["partialFilterExpression"]["session_id"] == {"$exists": True}
    client_session_call = next(
        call for call in index_calls if call[2].get("name") == "idx_chat_sessions_owner_initial_client_session"
    )
    assert client_session_call[2]["unique"] is True
    assert client_session_call[2]["partialFilterExpression"]["initial_client_session_id"] == {"$exists": True}


def test_list_lightweight_includes_document_filter_when_present():
    client, collection = _mongo(
        rows=[
            {
                "session_id": "s1",
                "title": "Doc",
                "message_count": 1,
                "last_message_preview": "ok",
                "business_id": "biz",
                "user_id": "u",
                "document_id": "doc_1",
                "surface": "document_chat",
            },
        ]
    )
    repo = ChatSessionRepository(client)
    items, total = repo.list_lightweight("biz", "u", document_id="doc_1", limit=5, skip=0)

    assert total == 1
    assert len(items) == 1
    assert items[0]["session_id"] == "s1"

    find_call = next(call for call in collection.calls if call[0] == "count_documents")
    assert find_call[0] == "count_documents"
    assert find_call[1]["document_id"] == "doc_1"
    assert find_call[1]["surface"] == "document_chat"


def test_list_lightweight_without_document_filters_document_chat_sessions():
    client, collection = _mongo(rows=[{"session_id": "s2", "title": "Other", "business_id": "biz", "user_id": "u"}])
    repo = ChatSessionRepository(client)
    repo.list_lightweight("biz", "u", document_id=None, limit=10, skip=0)

    last_call = collection.calls[-1]
    assert last_call[0] == "aggregate"
    pipeline = last_call[1]
    match_stage = next(stage for stage in pipeline if "$match" in stage)
    assert match_stage["$match"]["document_id"] is None
    assert match_stage["$match"]["surface"] == {"$ne": "document_chat"}


def test_list_lightweight_includes_record_sessions_as_normal_sessions():
    client, collection = _mongo(
        rows=[
            {
                "session_id": "session_record_m1",
                "title": "Matter",
                "business_id": "biz",
                "user_id": "u",
            }
        ]
    )
    repo = ChatSessionRepository(client)
    repo.list_lightweight("biz", "u", document_id=None, limit=10, skip=0)

    last_call = collection.calls[-1]
    pipeline = last_call[1]
    match_stage = next(stage for stage in pipeline if "$match" in stage)
    assert match_stage["$match"]["document_id"] is None
    assert match_stage["$match"]["surface"] == {"$ne": "document_chat"}


def test_get_by_id_delegates_to_find_one():
    client, collection = _mongo(
        rows=[
            {"session_id": "sess", "business_id": "biz", "user_id": "u"},
            {"session_id": "other", "business_id": "biz", "user_id": "u"},
        ]
    )
    repo = ChatSessionRepository(client)
    result = repo.get_by_id("sess", "biz", "u")

    assert result["session_id"] == "sess"
    assert collection.calls[-1][0] == "find_one"
    assert collection.calls[-1][1] == {"session_id": "sess", "business_id": "biz", "user_id": "u"}


def test_get_by_client_session_id_uses_initial_client_session_id():
    client, collection = _mongo(
        rows=[
            {
                "session_id": "sess",
                "business_id": "biz",
                "user_id": "u",
                "initial_client_session_id": "local_1",
            }
        ]
    )
    repo = ChatSessionRepository(client)
    result = repo.get_by_client_session_id("local_1", "biz", "u")

    assert result["session_id"] == "sess"
    assert collection.calls[-1][0] == "find_one"
    assert collection.calls[-1][1] == {
        "business_id": "biz",
        "user_id": "u",
        "initial_client_session_id": "local_1",
    }


def test_create_calls_insert():
    client, collection = _mongo()
    repo = ChatSessionRepository(client)
    repo.create({"session_id": "s1"})
    assert collection.calls[-1][0] == "insert_one"
    assert collection.calls[-1][1] == {"session_id": "s1"}


def test_update_title_uses_owner_scoped_query_without_messages_payload():
    client, collection = _mongo(rows=[{"session_id": "s1", "business_id": "biz", "user_id": "u", "messages": []}])
    repo = ChatSessionRepository(client)
    result = repo.update_title("s1", "biz", "u", "Renamed", "now")

    assert result["title"] == "Renamed"
    assert collection.calls[-1][0] == "find_one_and_update"
    assert collection.calls[-1][1] == {"session_id": "s1", "business_id": "biz", "user_id": "u"}
    assert collection.calls[-1][2] == {"$set": {"title": "Renamed", "updated_at": "now"}}


def test_update_session_scope_returns_false_when_session_missing():
    client, collection = _mongo(rows=[])
    repo = ChatSessionRepository(client)

    assert repo.update_session_scope(
        session_id="missing",
        business_id="biz",
        user_id="u",
        session_scope={"mode": "general", "revision": 0},
        updated_at="now",
    ) is False

    assert collection.calls[-1][0] == "update_one"
    assert collection.calls[-1][3] is False


def test_acquire_query_lock_claims_absent_lock():
    client, collection = _mongo(rows=[{"session_id": "s1", "business_id": "biz", "user_id": "u"}])
    repo = ChatSessionRepository(client)
    now = datetime(2026, 5, 30, tzinfo=timezone.utc)

    assert repo.acquire_query_lock(
        session_id="s1",
        business_id="biz",
        user_id="u",
        lock_id="lock-1",
        acquired_at=now,
        expires_at=now + timedelta(minutes=1),
    ) is True

    assert collection.rows[0]["query_lock"]["lock_id"] == "lock-1"
    assert collection.calls[-1][0] == "find_one_and_update"


def test_acquire_query_lock_rejects_active_lock():
    now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    client, collection = _mongo(
        rows=[
            {
                "session_id": "s1",
                "business_id": "biz",
                "user_id": "u",
                "query_lock": {"lock_id": "existing", "expires_at": now + timedelta(minutes=1)},
            }
        ]
    )
    repo = ChatSessionRepository(client)

    assert repo.acquire_query_lock(
        session_id="s1",
        business_id="biz",
        user_id="u",
        lock_id="lock-2",
        acquired_at=now,
        expires_at=now + timedelta(minutes=2),
    ) is False

    assert collection.rows[0]["query_lock"]["lock_id"] == "existing"


def test_acquire_query_lock_replaces_expired_lock():
    now = datetime(2026, 5, 30, tzinfo=timezone.utc)
    client, collection = _mongo(
        rows=[
            {
                "session_id": "s1",
                "business_id": "biz",
                "user_id": "u",
                "query_lock": {"lock_id": "expired", "expires_at": now - timedelta(seconds=1)},
            }
        ]
    )
    repo = ChatSessionRepository(client)

    assert repo.acquire_query_lock(
        session_id="s1",
        business_id="biz",
        user_id="u",
        lock_id="lock-2",
        acquired_at=now,
        expires_at=now + timedelta(minutes=2),
    ) is True

    assert collection.rows[0]["query_lock"]["lock_id"] == "lock-2"


def test_release_query_lock_matches_lock_owner():
    client, collection = _mongo(
        rows=[
            {
                "session_id": "s1",
                "business_id": "biz",
                "user_id": "u",
                "query_lock": {"lock_id": "lock-1", "expires_at": "later"},
            }
        ]
    )
    repo = ChatSessionRepository(client)

    assert repo.release_query_lock(
        session_id="s1",
        business_id="biz",
        user_id="u",
        lock_id="lock-1",
    ) is True

    assert "query_lock" not in collection.rows[0]


def test_release_query_lock_does_not_clear_another_lock_owner():
    client, collection = _mongo(
        rows=[
            {
                "session_id": "s1",
                "business_id": "biz",
                "user_id": "u",
                "query_lock": {"lock_id": "lock-current", "expires_at": "later"},
            }
        ]
    )
    repo = ChatSessionRepository(client)

    assert repo.release_query_lock(
        session_id="s1",
        business_id="biz",
        user_id="u",
        lock_id="lock-stale",
    ) is False

    assert collection.rows[0]["query_lock"]["lock_id"] == "lock-current"


def test_append_messages_once_short_circuits_without_messages():
    client, collection = _mongo()
    repo = ChatSessionRepository(client)
    assert repo.append_messages_once(
        session_id="s1",
        business_id="biz",
        user_id="u",
        messages=[],
        dedupe_key="d",
        title_on_insert="T",
        created_at="c",
        updated_at="u",
        last_message_preview=None,
    ) is False
    assert not any(call[0] == "update_one" for call in collection.calls)


def test_append_messages_once_updates_session_when_messages_present():
    client, collection = _mongo(rows=[{"session_id": "s1", "business_id": "biz", "user_id": "u", "messages": []}])
    repo = ChatSessionRepository(client)
    assert repo.append_messages_once(
        session_id="s1",
        business_id="biz",
        user_id="u",
        messages=[{"id": "m1"}],
        dedupe_key="d",
        title_on_insert="T",
        created_at="c",
        updated_at="u",
        last_message_preview="r",
        document_id="doc_1",
        surface="document_chat",
    ) is True
    assert collection.calls[-1][0] == "update_one"
    update_payload = collection.calls[-1][1]
    assert update_payload["session_id"] == "s1"
    assert update_payload["business_id"] == "biz"
    assert update_payload["user_id"] == "u"
    set_stage = next(
        stage["$set"]
        for stage in collection.calls[-1][2]
        if "$set" in stage and "surface" in stage["$set"]
    )
    assert set_stage["surface"] == "document_chat"
    assert set_stage["document_id"] == "doc_1"
    assert set_stage["title"]["$cond"][0]["$and"][1] == {"$eq": [{"$size": {"$ifNull": ["$messages", []]}}, 0]}
    assert collection.calls[-1][3] is False


def test_append_messages_once_does_not_create_missing_session_after_delete():
    client, collection = _mongo(rows=[])
    repo = ChatSessionRepository(client)

    assert repo.append_messages_once(
        session_id="deleted_session",
        business_id="biz",
        user_id="u",
        messages=[{"id": "m1"}],
        dedupe_key="d",
        title_on_insert="T",
        created_at="c",
        updated_at="u",
        last_message_preview="r",
    ) is False

    assert collection.rows == []
    assert collection.calls[-1][0] == "update_one"
    assert collection.calls[-1][1] == {"session_id": "deleted_session", "business_id": "biz", "user_id": "u"}
    assert collection.calls[-1][3] is False


def test_append_messages_once_clears_document_id_for_main_ask_ai_sessions():
    client, collection = _mongo(rows=[{"session_id": "s1", "business_id": "biz", "user_id": "u", "messages": []}])
    repo = ChatSessionRepository(client)
    repo.append_messages_once(
        session_id="s1",
        business_id="biz",
        user_id="u",
        messages=[{"id": "m1"}],
        dedupe_key="d",
        title_on_insert="T",
        created_at="c",
        updated_at="u",
        last_message_preview="r",
        document_id=None,
        surface="ask_ai",
    )

    set_stage = next(
        stage["$set"]
        for stage in collection.calls[-1][2]
        if "$set" in stage and "surface" in stage["$set"]
    )
    assert set_stage["surface"] == "ask_ai"
    assert set_stage["document_id"] is None


def test_delete_returns_bool_based_on_delete_count():
    client, collection = _mongo(rows=[{"session_id": "s1", "business_id": "biz", "user_id": "u"}])
    repo = ChatSessionRepository(client)
    assert repo.delete("s1", "biz", "u") is True
    assert collection.calls[-1][0] == "delete_one"


def test_find_empty_sessions_for_cleanup_uses_filters_and_limits():
    client, collection = _mongo(
        rows=[
            {
                "_id": "1",
                "business_id": "biz",
                "user_id": "u",
                "session_id": "s1",
                "message_count": 0,
                "created_at": "older",
            }
        ]
    )
    repo = ChatSessionRepository(client)
    results = repo.find_empty_sessions_for_cleanup(cutoff="zzzz", max_delete=2, business_id="biz")

    assert results[0]["session_id"] == "s1"
    last_call = collection.calls[-1]
    assert last_call[0] == "find"
    assert last_call[1]["business_id"] == "biz"
    assert last_call[1]["message_count"] == 0


def test_delete_sessions_by_ids_returns_zero_for_empty():
    client, collection = _mongo()
    repo = ChatSessionRepository(client)
    assert repo.delete_sessions_by_ids([]) == 0
    assert not any(call[0] == "delete_many" for call in collection.calls)


def test_delete_sessions_by_ids_deletes_matches():
    client, collection = _mongo(
        rows=[
            {"_id": "sid1"},
            {"_id": "sid2"},
        ]
    )
    repo = ChatSessionRepository(client)
    assert repo.delete_sessions_by_ids(["sid1"]) == 1
    assert collection.calls[-1][0] == "delete_many"
