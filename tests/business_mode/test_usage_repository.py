from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from typing import Any

from repositories.business_mode.repositories import UsageRepository

BIZ = "biz_usage_repo"


class FakeUpdateResult:
    def __init__(self, modified_count: int):
        self.modified_count = modified_count


class FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]):
        self._docs = docs

    def __iter__(self):
        return iter(self._docs)

    def sort(self, keys):
        docs = list(self._docs)
        for field, direction in reversed(keys):
            docs.sort(
                key=lambda doc: (
                    doc.get(field) is None,
                    doc.get(field) if doc.get(field) is not None else 0,
                ),
                reverse=direction < 0,
            )
        return FakeCursor(docs)

    def skip(self, count: int):
        return FakeCursor(self._docs[max(count, 0) :])

    def limit(self, count: int):
        return FakeCursor(self._docs[:count])


class FakeCollection:
    def __init__(self, name: str, docs: list[dict[str, Any]] | None = None):
        self.name = name
        self.docs = [deepcopy(doc) for doc in docs or []]

    def find_one(self, query: dict[str, Any]):
        return deepcopy(
            next((doc for doc in self.docs if self._matches(doc, query)), None)
        )

    def find_one_and_update(self, query, update, *, upsert=False, return_document=None):
        for doc in self.docs:
            if self._matches(doc, query):
                self._apply_update(doc, update, inserted=False)
                return deepcopy(doc)
        if not upsert:
            return None

        doc = {
            key: value for key, value in query.items() if not isinstance(value, dict)
        }
        self._apply_update(doc, update, inserted=True)
        self.docs.append(doc)
        return deepcopy(doc)

    def find(self, query: dict[str, Any], projection: dict[str, Any] | None = None):
        rows = [
            self._project(doc, projection)
            for doc in self.docs
            if self._matches(doc, query)
        ]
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

    def aggregate(self, pipeline: list[dict[str, Any]]):
        match = pipeline[0]["$match"]
        rows = [doc for doc in self.docs if self._matches(doc, match)]
        if not rows:
            return []
        return [
            {
                "_id": None,
                "active_matters": len(rows),
                "linked_documents": sum(
                    len(doc.get("linked_document_ids") or []) for doc in rows
                ),
            }
        ]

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

    def _apply_update(
        self, doc: dict[str, Any], update: dict[str, Any], *, inserted: bool
    ) -> None:
        if inserted:
            doc.update(update.get("$setOnInsert", {}))
        doc.update(update.get("$set", {}))
        for key in update.get("$unset", {}):
            doc.pop(key, None)

    def _project(self, doc: dict[str, Any], projection: dict[str, Any] | None):
        if not projection:
            return deepcopy(doc)
        return {
            key: deepcopy(doc[key])
            for key, include in projection.items()
            if include and key in doc
        }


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


def make_repo(
    *,
    matters: list[dict[str, Any]],
    kb_entries: list[dict[str, Any]] | None = None,
    custom_tools: list[dict[str, Any]] | None = None,
    resource_counts: list[dict[str, Any]] | None = None,
) -> tuple[UsageRepository, FakeDb]:
    db = FakeDb(
        {
            "usage_events": FakeCollection("usage_events"),
            "usage_summaries": FakeCollection("usage_summaries"),
            "business_mode_resource_counts": FakeCollection(
                "business_mode_resource_counts", resource_counts
            ),
            "business_mode_resource_count_events": FakeCollection(
                "business_mode_resource_count_events"
            ),
            "vertical_legal_matters": FakeCollection("vertical_legal_matters", matters),
            "knowledge_base_entries": FakeCollection(
                "knowledge_base_entries", kb_entries
            ),
        }
    )
    client = FakeClient(
        {"mcp-server": FakeDb({"tools": FakeCollection("tools", custom_tools)})}
    )
    db.client = client
    return (
        UsageRepository(
            SimpleNamespace(db=db, client=client, auto_create_indexes=False)
        ),
        db,
    )


def test_matter_usage_repairs_stale_active_matter_count_before_snapshot():
    repo, db = make_repo(
        matters=[
            {
                "business_id": BIZ,
                "matter_id": "matter-1",
                "is_active": True,
                "status": "active",
                "linked_document_ids": ["doc-1", "doc-2"],
            }
        ],
        resource_counts=[
            {"business_id": BIZ, "resource": "active_matters", "count": 0}
        ],
    )

    usage = repo.matter_usage(BIZ)

    assert usage == {"active_matters": 1, "linked_documents": 2}
    count_doc = db["business_mode_resource_counts"].find_one(
        {"business_id": BIZ, "resource": "active_matters"}
    )
    assert count_doc["count"] == 1
    assert count_doc["source"] == "repair_direct_matter_usage"


def test_matter_usage_counts_only_current_active_capacity_statuses():
    repo, _ = make_repo(
        matters=[
            {
                "business_id": BIZ,
                "matter_id": "active",
                "is_active": True,
                "status": "active",
                "linked_document_ids": ["a"],
            },
            {
                "business_id": BIZ,
                "matter_id": "stayed",
                "is_active": True,
                "status": "stayed",
                "linked_document_ids": ["s1", "s2"],
            },
            {
                "business_id": BIZ,
                "matter_id": "disposed",
                "is_active": True,
                "status": "disposed",
                "linked_document_ids": ["d"],
            },
            {
                "business_id": BIZ,
                "matter_id": "over-limit",
                "is_active": True,
                "status": "inactive_over_limit",
                "linked_document_ids": ["o"],
            },
            {
                "business_id": BIZ,
                "matter_id": "deleted",
                "is_active": False,
                "status": "active",
                "linked_document_ids": ["x"],
            },
        ],
    )

    usage = repo.matter_usage(BIZ)

    assert usage == {"active_matters": 2, "linked_documents": 3}


def test_downgrade_mark_over_limit_matters_ignores_disposed_matters():
    repo, db = make_repo(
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

    modified = repo.mark_over_limit_matters(BIZ, keep_limit=1)

    matters = {doc["matter_id"]: doc for doc in db["vertical_legal_matters"].docs}
    count_doc = db["business_mode_resource_counts"].find_one(
        {"business_id": BIZ, "resource": "active_matters"}
    )
    assert modified == 1
    assert matters["disposed"]["status"] == "disposed"
    assert matters["stayed"]["status"] == "inactive_over_limit"
    assert matters["stayed"]["plan_locked_from_status"] == "stayed"
    assert matters["stayed"]["plan_locked_at"] is not None
    assert count_doc["count"] == 1


def test_restore_over_limit_matters_preserves_original_capacity_status():
    repo, db = make_repo(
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

    marked = repo.mark_over_limit_matters(BIZ, keep_limit=0)
    restored = repo.restore_over_limit_matters(BIZ, target_limit=2)

    matters = {doc["matter_id"]: doc for doc in db["vertical_legal_matters"].docs}
    count_doc = db["business_mode_resource_counts"].find_one(
        {"business_id": BIZ, "resource": "active_matters"}
    )
    assert marked == 2
    assert restored == 2
    assert matters["active"]["status"] == "active"
    assert matters["stayed"]["status"] == "stayed"
    assert "plan_locked_from_status" not in matters["active"]
    assert "plan_locked_from_status" not in matters["stayed"]
    assert "plan_locked_at" not in matters["active"]
    assert "plan_locked_at" not in matters["stayed"]
    assert count_doc["count"] == 2


def test_restore_over_limit_matters_uses_only_active_capacity_slots():
    repo, db = make_repo(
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
                "matter_id": "disposed",
                "is_active": True,
                "status": "disposed",
                "next_date_sort": 2,
            },
            {
                "business_id": BIZ,
                "matter_id": "over-limit-1",
                "is_active": True,
                "status": "inactive_over_limit",
                "next_date_sort": 3,
            },
            {
                "business_id": BIZ,
                "matter_id": "over-limit-2",
                "is_active": True,
                "status": "inactive_over_limit",
                "next_date_sort": 4,
            },
        ],
    )

    restored = repo.restore_over_limit_matters(BIZ, target_limit=2)

    count_doc = db["business_mode_resource_counts"].find_one(
        {"business_id": BIZ, "resource": "active_matters"}
    )
    restored_docs = [
        doc for doc in db["vertical_legal_matters"].docs if doc["status"] == "active"
    ]
    assert restored == 1
    assert len(restored_docs) == 2
    assert count_doc["count"] == 2


def test_kb_count_matches_active_resolution_contract():
    repo, _ = make_repo(
        matters=[],
        kb_entries=[
            {
                "business_id": BIZ,
                "entry_id": "active",
                "status": "active",
                "is_active": True,
            },
            {
                "business_id": BIZ,
                "entry_id": "inactive-flag",
                "status": "active",
                "is_active": False,
            },
            {
                "business_id": BIZ,
                "entry_id": "archived",
                "status": "archived",
                "is_active": True,
            },
            {
                "business_id": "other",
                "entry_id": "other",
                "status": "active",
                "is_active": True,
            },
        ],
    )

    assert repo.count_kb_entries(BIZ) == 1


def test_downgrade_kb_entries_blocks_resolution_and_restores_only_plan_disabled_entries():
    repo, db = make_repo(
        matters=[],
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

    deactivated = repo.deactivate_over_limit_kb_entries(BIZ, keep_limit=1)
    restored = repo.restore_over_limit_kb_entries(BIZ, target_limit=2)

    entries = {doc["entry_id"]: doc for doc in db["knowledge_base_entries"].docs}
    active_entries = [
        doc
        for doc in entries.values()
        if doc["status"] == "active" and doc.get("is_active") is not False
    ]
    assert deactivated == 2
    assert restored == 1
    assert len(active_entries) == 2
    assert entries["user-archived"]["status"] == "archived"
    assert entries["user-archived"].get("disabled_by_plan") is None


def test_custom_tool_count_repairs_stale_cache_from_source_collection():
    repo, db = make_repo(
        matters=[],
        custom_tools=[
            {"_id": "custom-1", "business_id": BIZ, "created_by": "user"},
            {"_id": "system", "business_id": BIZ, "created_by": "system"},
            {"_id": "other", "business_id": "other", "created_by": "user"},
        ],
        resource_counts=[{"business_id": BIZ, "resource": "custom_tools", "count": 0}],
    )

    count = repo.count_custom_tools(BIZ)

    count_doc = db["business_mode_resource_counts"].find_one(
        {"business_id": BIZ, "resource": "custom_tools"}
    )
    assert count == 1
    assert count_doc["count"] == 1
    assert count_doc["source"] == "repair_direct_custom_tool_count"


def test_downgrade_custom_tools_disables_and_restores_only_plan_disabled_tools():
    repo, db = make_repo(
        matters=[],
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

    disabled = repo.deactivate_over_limit_custom_tools(BIZ, keep_limit=2)
    restored = repo.restore_over_limit_custom_tools(BIZ, target_limit=3)

    tools = {doc["_id"]: doc for doc in db.client["mcp-server"]["tools"].docs}
    enabled_custom = [
        doc
        for doc in tools.values()
        if doc["business_id"] == BIZ
        and doc.get("created_by") != "system"
        and doc.get("enabled") is not False
    ]
    assert disabled == 2
    assert restored == 1
    assert len(enabled_custom) == 3
    assert tools["user-disabled"].get("disabled_by_plan") is None
    assert tools["system"]["enabled"] is True
