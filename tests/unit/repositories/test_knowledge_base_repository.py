import pytest

from repositories.knowledge_base import KnowledgeBaseRepository
from tests.unit.support.fakes.mongo import FakeCursor, FakeMongo, FakeMongoCollection


class _FakeKnowledgeBaseCollection(FakeMongoCollection):
    def __init__(self, rows=None):
        super().__init__(rows=rows)

    def _matches(self, doc, query):
        if not query:
            return True

        if "$or" in query:
            return any(self._matches(doc, clause) for clause in query["$or"])
        if "$and" in query:
            return all(self._matches(doc, clause) for clause in query["$and"])

        for key, value in query.items():
            if key in ("$or", "$and"):
                continue
            if isinstance(value, dict):
                if "$in" in value:
                    if doc.get(key) not in list(value["$in"]):
                        return False
                    continue
                if "$ne" in value and doc.get(key) == value["$ne"]:
                    return False
                    continue
                if "$regex" in value:
                    text = str(doc.get(key, ""))
                    pattern = value["$regex"]
                    if value.get("$options", "").lower().find("i") >= 0:
                        text = text.lower()
                        pattern = pattern.lower()
                    if pattern not in text:
                        return False
                    continue
                if "$size" in value:
                    try:
                        expected_len = int(value["$size"])
                    except (TypeError, ValueError):
                        return False
                    if len(doc.get(key, [])) != expected_len:
                        return False
                    continue
            else:
                if doc.get(key) != value:
                    return False
        return True

    def find(self, query, projection=None):
        self.calls.append(("find", query, projection))

        if (
            isinstance(query, dict)
            and "entry_id" in query
            and isinstance(query["entry_id"], dict)
            and "$in" in query["entry_id"]
        ):
            requested_ids = set(str(entry_id) for entry_id in query["entry_id"].get("$in", []) if str(entry_id).strip())
            matches = []
            for doc in self.rows:
                if (
                    str(doc.get("entry_id")) in requested_ids
                    and doc.get("status") == query.get("status")
                    and doc.get("business_id") == query.get("business_id")
                ):
                    matches.append(doc)
            return FakeCursor(matches)

        return FakeCursor(self.rows)


def _mongo(rows=None):
    collection = _FakeKnowledgeBaseCollection(rows=rows)
    return FakeMongo(collection_name="knowledge_base_entries", collection=collection), collection


def test_init_builds_all_indexes():
    client, collection = _mongo()
    KnowledgeBaseRepository(client)

    index_calls = [call for call in collection.calls if call[0] == "create_index"]
    assert len(index_calls) == 7
    assert any("idx_resolution_main" in call[2].get("name", "") for call in index_calls)


def test_find_by_id():
    client, collection = _mongo(
        rows=[
            {"entry_id": "kb_1", "business_id": "biz", "title": "Found"},
        ]
    )
    repo = KnowledgeBaseRepository(client)
    result = repo.find_by_id("kb_1", "biz")

    assert result["entry_id"] == "kb_1"
    assert result["business_id"] == "biz"

    last_call = collection.calls[-1]
    assert last_call[0] == "find_one"
    assert last_call[1]["entry_id"] == "kb_1"
    assert last_call[1]["business_id"] == "biz"


def test_find_by_id_missing_returns_none():
    client, collection = _mongo(rows=[])
    repo = KnowledgeBaseRepository(client)
    assert repo.find_by_id("missing", "biz") is None
    assert collection.calls[-1][0] == "find_one"
    assert collection.calls[-1][1]["entry_id"] == "missing"


def test_find_active_by_ids_removes_duplicates_and_preserves_request_order():
    client, collection = _mongo(
        rows=[
            {"entry_id": "a", "business_id": "biz", "status": "active"},
            {"entry_id": "b", "business_id": "biz", "status": "active"},
            {"entry_id": "c", "business_id": "biz", "status": "inactive"},
        ]
    )
    repo = KnowledgeBaseRepository(client)

    assert [doc["entry_id"] for doc in repo.find_active_by_ids("biz", ["a", "missing", "a", "", "b", "c"])] == [
        "a",
        "b",
    ]

    last_call = collection.calls[-1]
    assert last_call[0] == "find"
    assert last_call[1]["business_id"] == "biz"
    assert last_call[1]["status"] == "active"
    assert last_call[1]["entry_id"] == {"$in": ["a", "missing", "b", "c"]}


def test_find_by_business_builds_filters_and_sort_fallback():
    client, collection = _mongo(
        rows=[
            {"entry_id": "x", "business_id": "biz", "status": "active"},
            {"entry_id": "y", "business_id": "biz", "status": "active"},
        ]
    )

    # force a stable total to exercise total_pages calculation explicitly
    collection.count_documents = lambda query: 7

    repo = KnowledgeBaseRepository(client)
    result = repo.find_by_business(
        business_id="biz",
        entry_type="style_guide",
        is_active=True,
        tags=["tag1", "tag2"],
        search="ReadMe",
        sort_by="unknown",
        sort_order="asc",
        page=2,
        page_size=1,
    )

    assert result["page"] == 2
    assert result["total_pages"] == 7
    assert result["total"] == 7
    assert len(result["items"]) == 2

    find_call = collection.calls[-1]
    assert find_call[0] == "find"
    assert find_call[1]["business_id"] == "biz"
    assert find_call[1]["entry_type"] == "style_guide"
    assert find_call[1]["status"] == "active"
    assert find_call[1]["tags"] == {"$in": ["tag1", "tag2"]}
    assert find_call[1]["$or"]


def test_find_active_for_context_with_auto_apply_and_tools():
    client, collection = _mongo(
        rows=[
            {"scope": "business", "priority": 1, "status": "active", "business_id": "biz"},
            {"scope": "document_context", "priority": 10, "status": "active", "business_id": "biz"},
        ]
    )
    repo = KnowledgeBaseRepository(client)

    result = repo.find_active_for_context(
        "biz",
        domain="banking",
        active_tools=["search"],
        auto_apply_only=True,
        entry_types=["style", "template"],
        document_id="doc_1",
    )

    assert [r["scope"] for r in result] == ["business", "document_context"] or [r["scope"] for r in result] == [
        "document_context",
        "business",
    ]

    last_call = collection.calls[-1]
    assert last_call[0] == "find"
    and_call = [c for c in collection.calls if c[0] == "find"][0][1]
    assert and_call["$and"][0]["$or"][0]["scope"] == "business"
    assert and_call["$and"][0]["$or"][2]["scope_ref"] == "doc_1"


def test_find_by_content_hash_and_count():
    client, collection = _mongo(rows=[{"entry_id": "abc", "business_id": "biz", "content_hash": "abc"}])
    repo = KnowledgeBaseRepository(client)

    assert repo.find_by_content_hash("biz", "abc")["entry_id"] == "abc"

    collection.count_documents = lambda query: 7
    assert repo.count_by_business("biz") == 7


def test_get_stats_with_empty_data():
    client, collection = _mongo()

    def _aggregate_zero(pipeline):
        if any("$group" in str(stage) for stage in pipeline):
            pipeline_text = str(pipeline)
            if "_id" in pipeline_text and "total_entries" in pipeline_text:
                return iter([{"_id": None, "total_entries": 2, "active_entries": 2, "total_usage_count": 8}])
            if "$entry_type" in pipeline_text:
                return iter([{"_id": "style", "count": 1}])
            return iter([{"_id": "business", "count": 4}])
        return iter([])

    collection.aggregate = lambda pipeline: _aggregate_zero(pipeline)

    repo = KnowledgeBaseRepository(client)
    summary = repo.get_stats("biz")

    assert summary["total_entries"] == 2
    assert summary["active_entries"] == 2
    assert summary["total_usage_count"] == 8
    assert summary["by_type"] == {"style": 1}
    assert summary["by_scope"] == {"business": 4}


def test_insert_raises_when_duplicate():
    client, collection = _mongo()

    def _raise_duplicate(*_args, **_kwargs):
        from pymongo.errors import DuplicateKeyError

        raise DuplicateKeyError("dup")

    collection.insert_one = _raise_duplicate
    repo = KnowledgeBaseRepository(client)

    with pytest.raises(ValueError, match="An entry with identical content already exists"):
        repo.insert({"entry_id": "dup"})


def test_update_fields_returns_match_status():
    client, collection = _mongo(rows=[{"entry_id": "e", "business_id": "biz"}])
    repo = KnowledgeBaseRepository(client)
    assert repo.update_fields("e", "biz", {"status": "archived"}) is True

    last_call = collection.calls[-1]
    assert last_call[0] == "update_one"
    assert last_call[1]["entry_id"] == "e"
    assert last_call[1]["business_id"] == "biz"


def test_delete_returns_true_and_deletes():
    client, collection = _mongo(rows=[{"entry_id": "e", "business_id": "biz"}])
    repo = KnowledgeBaseRepository(client)
    assert repo.delete("e", "biz") is True
    assert collection.calls[-1][0] == "delete_one"


def test_bulk_increment_usage_skips_empty():
    client, collection = _mongo()
    repo = KnowledgeBaseRepository(client)
    repo.bulk_increment_usage("biz", [])
    repo.bulk_increment_usage("", ["a"])
    assert not any(call[0] == "update_many" for call in collection.calls)


def test_bulk_increment_usage_updates_usage_for_list():
    client, collection = _mongo()
    repo = KnowledgeBaseRepository(client)
    repo.bulk_increment_usage("biz", ["a", "b", "c"])
    last_call = collection.calls[-1]
    assert last_call[0] == "update_many"
    assert last_call[1]["business_id"] == "biz"
    assert last_call[1]["entry_id"]["$in"] == ["a", "b", "c"]
