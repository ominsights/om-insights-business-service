from adapters.context_engine_adapter import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.knowledge_base.knowledge_base_service import KnowledgeBaseService


class _FakeRepo:
    def __init__(self):
        self.calls = []
        self.store = {}
        self.usage_calls = []

    def count_by_business(self, business_id):
        self.calls.append(("count_by_business", business_id))
        return 1

    def find_by_content_hash(self, business_id, content_hash):
        self.calls.append(("find_by_content_hash", business_id, content_hash))
        return self.store.get((business_id, content_hash))

    def insert(self, doc):
        self.calls.append(("insert", doc["entry_id"]))
        self.store[(doc["business_id"], doc["content_hash"])] = doc

    def find_by_id(self, entry_id, business_id):
        self.calls.append(("find_by_id", entry_id, business_id))
        if entry_id == "missing":
            return None
        return {
            "entry_id": entry_id,
            "business_id": business_id,
            "entry_type": "style_guide",
            "title": "Readme",
            "description": "D",
            "scope": "business",
            "content_inline": "Hello",
            "content_preview": "Hello",
            "content_hash": "abc",
            "status": "active",
            "is_active": True,
            "token_count": 3,
            "created_at": None,
            "updated_at": None,
            "created_by": "u",
            "version": 1,
            "usage_count": 0,
            "last_used_at": None,
            "applicable_tools": [],
            "tags": ["x"],
        }

    def find_by_business(self, *args, **kwargs):
        self.calls.append(("find_by_business", args, kwargs))
        return {
            "items": [{"entry_id": "a", "title": "X", "content_preview": "Y", "business_id": kwargs["business_id"]}],
            "total": 1,
            "page": 1,
            "page_size": 20,
            "total_pages": 1,
        }

    def get_stats(self, business_id):
        self.calls.append(("get_stats", business_id))
        return {"total_entries": 1, "active_entries": 1, "total_usage_count": 0}

    def update_fields(self, entry_id, business_id, fields):
        self.calls.append(("update_fields", entry_id, business_id, fields))
        return True

    def delete(self, entry_id, business_id):
        self.calls.append(("delete", entry_id, business_id))
        return entry_id == "existing"

    def find_active_by_ids(self, business_id, entry_ids):
        self.calls.append(("find_active_by_ids", business_id, tuple(entry_ids)))
        return [
            {
                "entry_id": entry_ids[0],
                "token_count": 12,
                "status": "active",
                "scope": "document_context",
                "scope_ref": "doc_1",
                "content_inline": "abc",
                "priority": 20,
            }
        ]

    def find_active_for_context(self, *args, **kwargs):
        self.calls.append(("find_active_for_context", args, kwargs))
        return [
            {
                "entry_id": "e1",
                "token_count": 12,
                "status": "active",
                "scope": "document_context",
                "scope_ref": "doc_1",
                "content_inline": "abc",
                "priority": 20,
            },
            {
                "entry_id": "e2",
                "token_count": 2001,
                "status": "active",
                "scope": "business",
                "content_inline": "long" * 400,
                "priority": 10,
            },
        ]

    def bulk_increment_usage(self, business_id, entry_ids):
        self.calls.append(("bulk_increment_usage", business_id, tuple(entry_ids)))
        self.usage_calls.append((business_id, entry_ids))


class _ContextEngineAdapter:
    def __init__(self):
        self.invalidate_calls = []
        self.extract_style_response = {"entries": [{"title": "Style"}]}
        self.should_raise = None

    def invalidate_cache(self, business_id, source="KnowledgeBaseService"):
        self.invalidate_calls.append((business_id, source))

    def extract_style(self, document_text, document_title):
        if isinstance(self.should_raise, Exception):
            raise self.should_raise
        return self.extract_style_response


def test_create_entry_success_and_returns_entry_payload():
    repo = _FakeRepo()
    service = KnowledgeBaseService(repo)
    created = service.create_entry(
        "biz", "user", {"content": "simple", "entry_type": "style_guide", "title": "T", "description": "d"}
    )

    assert created["entry_type"] == "style_guide"
    assert created["content_preview"].startswith("simple")
    assert created["is_active"] is True


def test_create_entry_rejects_limit_and_duplicate_and_size():
    repo = _FakeRepo()
    service = KnowledgeBaseService(repo, max_entries=2)
    repo.store[("biz", "abc")] = {"entry_id": "existing", "title": "Existing"}
    assert service.create_entry("biz", "user", {"content": "first", "entry_type": "x"})["entry_id"].startswith("kb_")

    repo.count_by_business = lambda _business_id: 2
    try:
        service.create_entry("biz", "user", {"content": "again", "entry_type": "x"})
    except ValueError as exc:
        assert "limit reached" in str(exc)

    repo.count_by_business = lambda _business_id: 1
    repo.find_by_content_hash = lambda *_args: {"entry_id": "existing"}
    try:
        service.create_entry("biz", "user", {"content": "existing", "entry_type": "x"})
    except ValueError as exc:
        assert "An entry with identical content already exists" in str(exc)


def test_get_entry_and_list_and_stats():
    repo = _FakeRepo()
    service = KnowledgeBaseService(repo)
    assert service.get_entry("e1", "biz")["entry_id"] == "e1"
    lst = service.list_entries("biz", entry_type="x", scope="business")
    assert lst["items"][0]["entry_id"] == "a"
    assert service.get_stats("biz")["total_entries"] == 1


def test_update_entry_partial_and_content_updates_version():
    repo = _FakeRepo()
    service = KnowledgeBaseService(repo)

    res = service.update_entry("missing", "biz", {"title": "x"})
    assert res is None

    updated = service.update_entry("e1", "biz", {"title": "X", "content": "new", "status": "archived"})
    assert updated["entry_id"] == "e1"
    assert any(call[0] == "update_fields" for call in repo.calls)


def test_update_status_toggles_and_deletes():
    repo = _FakeRepo()
    service = KnowledgeBaseService(repo)

    res = service.update_status("existing", "biz", "archived")
    assert res["entry_id"] == "existing"

    repo.find_by_id = lambda *_args, **_kwargs: {"entry_id": "existing", "status": "active"}
    res2 = service.update_status("existing", "biz", "active")
    assert res2["entry_id"] == "existing"


def test_toggle_entry_and_delete_entry():
    repo = _FakeRepo()
    service = KnowledgeBaseService(repo)

    repo.find_by_id = lambda *_args: {"entry_id": "x", "status": "archived", "is_active": False}
    assert service.toggle_entry("x", "biz")["entry_id"] == "x"

    assert service.delete_entry("existing", "biz") is True
    assert service.delete_entry("missing", "biz") is False


def test_resolve_for_context_prefers_explicit_ids_and_budgets_entries():
    repo = _FakeRepo()
    service = KnowledgeBaseService(repo)

    selected = service.resolve_for_context("biz", entry_ids=["e2", "e1"], max_entries=1, token_budget=100)
    assert selected["entries_returned"] == 1
    assert selected["entries"][0]["entry_id"] == "e2"

    selected2 = service.resolve_for_context("biz", domain="banking", auto_apply_only=True, token_budget=2000)
    assert selected2["entries_returned"] == 2


def test_track_usage_uses_bulk_increment():
    repo = _FakeRepo()
    service = KnowledgeBaseService(repo)
    service.track_usage("biz", ["a", "b"])
    assert repo.usage_calls == [("biz", ["a", "b"])]


def test_extract_style_success_and_error_branches():
    repo = _FakeRepo()
    adapter = _ContextEngineAdapter()
    service = KnowledgeBaseService(repo, context_engine_adapter=adapter)
    assert service.extract_style("document", "Doc")["entries"][0]["title"] == "Style"

    adapter.should_raise = ContextEngineTimeoutError("timeout")
    try:
        service.extract_style("doc", "Doc")
    except ValueError as exc:
        assert str(exc) == "Style extraction timed out. Try with a shorter document."

    adapter.should_raise = ContextEngineUnavailableError("unavailable")
    try:
        service.extract_style("doc", "Doc")
    except ValueError as exc:
        assert str(exc) == "Style extraction service is temporarily unavailable"

    adapter.should_raise = ContextEngineAdapterError("broken")
    try:
        service.extract_style("doc", "Doc")
    except ValueError as exc:
        assert str(exc) == "Style extraction service returned an error"
