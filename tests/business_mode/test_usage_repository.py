from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from typing import Any

from pymongo.errors import DuplicateKeyError

from repositories.business_mode import ResourceCountRepository
from repositories.knowledge_base import KnowledgeBaseRepository
from repositories.tools import McpCustomToolRepository
from repositories.verticals.legal import LegalMatterRepository

BIZ = "biz_usage_repo"


class FakeUpdateResult:
    def __init__(self, modified_count: int):
        self.modified_count = modified_count


class FakeInsertResult:
    def __init__(self, inserted_id: str | None = None):
        self.inserted_id = inserted_id


class FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]):
        self._docs = docs

    def __iter__(self):
        return iter(self._docs)

    def sort(self, keys, direction=None):
        docs = list(self._docs)
        sort_keys = [(keys, direction or 1)] if isinstance(keys, str) else list(keys)
        for field, sort_direction in reversed(sort_keys):
            docs.sort(
                key=lambda doc: (
                    doc.get(field) is None,
                    doc.get(field) if doc.get(field) is not None else 0,
                ),
                reverse=sort_direction < 0,
            )
        return FakeCursor(docs)

    def skip(self, count: int):
        return FakeCursor(self._docs[max(count, 0) :])

    def limit(self, count: int):
        return FakeCursor(self._docs[: max(count, 0)])


class FakeCollection:
    """Tiny Mongo collection fake for repository contract tests only."""

    def __init__(self, name: str, docs: list[dict[str, Any]] | None = None):
        self.name = name
        self.docs = [deepcopy(doc) for doc in docs or []]
        self.inserted_keys: set[str] = set()

    def insert_one(self, doc: dict[str, Any]):
        idempotency_key = doc.get("idempotency_key") or doc.get("usage_idempotency_key")
        if idempotency_key:
            if idempotency_key in self.inserted_keys:
                raise DuplicateKeyError("duplicate idempotency key")
            self.inserted_keys.add(idempotency_key)
        self.docs.append(deepcopy(doc))
        return FakeInsertResult(doc.get("_id"))

    def find_one(self, query: dict[str, Any]):
        return deepcopy(next((doc for doc in self.docs if self._matches(doc, query)), None))

    def find_one_and_update(self, query, update, *, upsert=False, return_document=None):
        del return_document
        for doc in self.docs:
            if self._matches(doc, query):
                self._apply_update(doc, update, inserted=False)
                return deepcopy(doc)
        if not upsert:
            return None

        doc = {key: value for key, value in query.items() if not isinstance(value, dict)}
        self._apply_update(doc, update, inserted=True)
        self.docs.append(doc)
        return deepcopy(doc)

    def find(self, query: dict[str, Any], projection: dict[str, Any] | None = None):
        rows = [self._project(doc, projection) for doc in self.docs if self._matches(doc, query)]
        return FakeCursor(rows)

    def count_documents(self, query: dict[str, Any]) -> int:
        return len([doc for doc in self.docs if self._matches(doc, query)])

    def update_many(self, query: dict[str, Any], update: dict[str, Any]):
        modified = 0
        for doc in self.docs:
            if self._matches(doc, query):
                self._apply_update(doc, update, inserted=False)
                modified += 1
        return FakeUpdateResult(modified)

    def _matches(self, doc: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, expected in query.items():
            value = doc.get(key)
            if isinstance(expected, dict):
                if "$in" in expected and value not in expected["$in"]:
                    return False
                if "$ne" in expected and value == expected["$ne"]:
                    return False
                continue
            if value != expected:
                return False
        return True

    def _apply_update(self, doc: dict[str, Any], update: dict[str, Any], *, inserted: bool) -> None:
        if inserted:
            doc.update(update.get("$setOnInsert", {}))
        doc.update(update.get("$set", {}))
        for key, value in update.get("$inc", {}).items():
            doc[key] = int(doc.get(key) or 0) + int(value)
        for key in update.get("$unset", {}):
            doc.pop(key, None)

    def _project(self, doc: dict[str, Any], projection: dict[str, Any] | None):
        if not projection:
            return deepcopy(doc)
        return {key: deepcopy(doc[key]) for key, include in projection.items() if include and key in doc}


class FakeDb:
    def __init__(self, collections: dict[str, FakeCollection]):
        self.collections = collections
        self.client = None

    def __getitem__(self, name: str) -> FakeCollection:
        self.collections.setdefault(name, FakeCollection(name))
        return self.collections[name]


class FakeClient:
    def __init__(self, dbs: dict[str, FakeDb]):
        self.dbs = dbs

    def __getitem__(self, name: str) -> FakeDb:
        self.dbs.setdefault(name, FakeDb({}))
        return self.dbs[name]


def make_adapter(
    *,
    matters: list[dict[str, Any]] | None = None,
    kb_entries: list[dict[str, Any]] | None = None,
    custom_tools: list[dict[str, Any]] | None = None,
    resource_counts: list[dict[str, Any]] | None = None,
):
    db = FakeDb(
        {
            "business_mode_resource_counts": FakeCollection("business_mode_resource_counts", resource_counts),
            "business_mode_resource_count_events": FakeCollection("business_mode_resource_count_events"),
            "vertical_legal_matters": FakeCollection("vertical_legal_matters", matters),
            "knowledge_base_entries": FakeCollection("knowledge_base_entries", kb_entries),
        }
    )
    client = FakeClient({"mcp-server": FakeDb({"tools": FakeCollection("tools", custom_tools)})})
    db.client = client
    return SimpleNamespace(db=db, client=client, auto_create_indexes=False)


def test_resource_counts_are_precomputed_and_do_not_repair_from_domain_collections():
    repo = ResourceCountRepository(
        make_adapter(
            matters=[
                {
                    "business_id": BIZ,
                    "matter_id": "matter-1",
                    "is_active": True,
                    "status": "active",
                    "linked_document_ids": ["doc-1", "doc-2"],
                }
            ],
            kb_entries=[
                {
                    "business_id": BIZ,
                    "entry_id": "kb-1",
                    "status": "active",
                    "is_active": True,
                }
            ],
            custom_tools=[{"_id": "custom-1", "business_id": BIZ, "created_by": "user"}],
            resource_counts=[
                {"business_id": BIZ, "resource": "active_matters", "count": 0},
                {"business_id": BIZ, "resource": "linked_documents", "count": 0},
                {"business_id": BIZ, "resource": "kb_entries", "count": 0},
                {"business_id": BIZ, "resource": "custom_tools", "count": 0},
            ],
        )
    )

    assert repo.matter_usage(BIZ) == {"active_matters": 0, "linked_documents": 0}
    assert repo.count_kb_entries(BIZ) == 0
    assert repo.count_custom_tools(BIZ) == 0


def test_resource_counter_delta_is_idempotent_and_clamped():
    repo = ResourceCountRepository(make_adapter())

    first = repo.record_resource_delta(
        business_id=BIZ,
        resource="active_matters",
        delta=1,
        source="legal_matter_create",
        idempotency_key="matter-1:create",
    )
    replay = repo.record_resource_delta(
        business_id=BIZ,
        resource="active_matters",
        delta=1,
        source="legal_matter_create",
        idempotency_key="matter-1:create",
    )
    clamped = repo.record_resource_delta(
        business_id=BIZ,
        resource="active_matters",
        delta=-10,
        source="legal_matter_delete",
        idempotency_key="matter-1:delete",
    )

    assert first["count"] == 1
    assert replay["count"] == 1
    assert clamped["count"] == 0


def test_matter_capacity_methods_ignore_disposed_matters():
    adapter = make_adapter(
        matters=[
            {
                "business_id": BIZ,
                "matter_id": "disposed",
                "is_active": True,
                "status": "disposed",
                "next_date_sort": 0,
            },
            {
                "business_id": BIZ,
                "matter_id": "active",
                "is_active": True,
                "status": "active",
                "next_date_sort": 1,
            },
            {
                "business_id": BIZ,
                "matter_id": "stayed",
                "is_active": True,
                "status": "stayed",
                "next_date_sort": 2,
            },
        ],
    )
    repo = LegalMatterRepository(adapter)

    candidates = repo.find_active_matter_lock_candidates(
        BIZ, statuses=("active", "stayed"), keep_limit=1
    )
    modified = repo.mark_matters_plan_locked(BIZ, candidates)

    matters = {doc["matter_id"]: doc for doc in adapter.db["vertical_legal_matters"].docs}
    assert modified == 1
    assert matters["disposed"]["status"] == "disposed"
    assert matters["stayed"]["status"] == "inactive_over_limit"
    assert matters["stayed"]["plan_locked_from_status"] == "stayed"
    assert matters["stayed"]["plan_locked_at"] is not None


def test_matter_capacity_restore_preserves_original_capacity_status():
    adapter = make_adapter(
        matters=[
            {
                "business_id": BIZ,
                "matter_id": "active",
                "is_active": True,
                "status": "active",
                "next_date_sort": 1,
            },
            {
                "business_id": BIZ,
                "matter_id": "stayed",
                "is_active": True,
                "status": "stayed",
                "next_date_sort": 2,
            },
        ],
    )
    repo = LegalMatterRepository(adapter)

    candidates = repo.find_active_matter_lock_candidates(
        BIZ, statuses=("active", "stayed"), keep_limit=0
    )
    marked = repo.mark_matters_plan_locked(BIZ, candidates)
    restore_candidates = repo.find_plan_locked_matter_candidates(BIZ, limit=2)
    restored = repo.restore_plan_locked_matters(BIZ, restore_candidates)

    matters = {doc["matter_id"]: doc for doc in adapter.db["vertical_legal_matters"].docs}
    assert marked == 2
    assert restored == 2
    assert matters["active"]["status"] == "active"
    assert matters["stayed"]["status"] == "stayed"
    assert "plan_locked_from_status" not in matters["active"]
    assert "plan_locked_from_status" not in matters["stayed"]


def test_kb_capacity_methods_touch_only_active_plan_disabled_entries():
    adapter = make_adapter(
        kb_entries=[
            {
                "business_id": BIZ,
                "entry_id": "keep",
                "status": "active",
                "is_active": True,
                "updated_at": 4,
            },
            {
                "business_id": BIZ,
                "entry_id": "disable-1",
                "status": "active",
                "is_active": True,
                "updated_at": 3,
            },
            {
                "business_id": BIZ,
                "entry_id": "disable-2",
                "status": "active",
                "is_active": True,
                "updated_at": 2,
            },
            {
                "business_id": BIZ,
                "entry_id": "user-archived",
                "status": "archived",
                "is_active": False,
                "updated_at": 1,
            },
        ],
    )
    repo = KnowledgeBaseRepository(adapter)

    assert repo.count_active(BIZ) == 3
    entry_ids = repo.find_active_entry_ids_after_limit(BIZ, keep_limit=1)
    deactivated = repo.mark_entries_plan_disabled(BIZ, entry_ids)
    restore_ids = repo.find_plan_disabled_entry_ids(BIZ, limit=1)
    restored = repo.restore_plan_disabled_entries(BIZ, restore_ids)

    entries = {doc["entry_id"]: doc for doc in adapter.db["knowledge_base_entries"].docs}
    active_entries = [
        doc for doc in entries.values() if doc["status"] == "active" and doc.get("is_active") is not False
    ]
    assert deactivated == 2
    assert restored == 1
    assert len(active_entries) == 2
    assert entries["user-archived"]["status"] == "archived"
    assert entries["user-archived"].get("disabled_by_plan") is None


def test_custom_tool_capacity_methods_skip_system_and_user_disabled_tools():
    adapter = make_adapter(
        custom_tools=[
            {
                "_id": "enabled-1",
                "business_id": BIZ,
                "created_by": "user",
                "enabled": True,
                "updated_at": 5,
            },
            {
                "_id": "enabled-2",
                "business_id": BIZ,
                "created_by": "user",
                "enabled": True,
                "updated_at": 4,
            },
            {
                "_id": "disable-1",
                "business_id": BIZ,
                "created_by": "user",
                "enabled": True,
                "updated_at": 3,
            },
            {
                "_id": "disable-2",
                "business_id": BIZ,
                "created_by": "user",
                "enabled": True,
                "updated_at": 2,
            },
            {
                "_id": "user-disabled",
                "business_id": BIZ,
                "created_by": "user",
                "enabled": False,
                "updated_at": 1,
            },
            {
                "_id": "system",
                "business_id": BIZ,
                "created_by": "system",
                "enabled": True,
                "updated_at": 6,
            },
        ],
    )
    repo = McpCustomToolRepository(adapter)

    tool_ids = repo.find_enabled_custom_tool_ids_after_limit(BIZ, keep_limit=2)
    disabled = repo.mark_custom_tools_plan_disabled(BIZ, tool_ids)
    restore_ids = repo.find_plan_disabled_custom_tool_ids(BIZ, limit=1)
    restored = repo.restore_plan_disabled_custom_tools(BIZ, restore_ids)

    tools = {doc["_id"]: doc for doc in adapter.client["mcp-server"]["tools"].docs}
    enabled_custom = [
        doc
        for doc in tools.values()
        if doc["business_id"] == BIZ and doc.get("created_by") != "system" and doc.get("enabled") is not False
    ]
    assert disabled == 2
    assert restored == 1
    assert len(enabled_custom) == 3
    assert tools["user-disabled"].get("disabled_by_plan") is None
    assert tools["system"]["enabled"] is True
