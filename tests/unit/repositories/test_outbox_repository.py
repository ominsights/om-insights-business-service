from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from typing import Any

from pymongo.errors import DuplicateKeyError

from repositories.common import OutboxEventRepository


class FakeInsertResult:
    def __init__(self, inserted_id: str | None = None):
        self.inserted_id = inserted_id


class FakeUpdateResult:
    def __init__(self, modified_count: int):
        self.modified_count = modified_count


class FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]):
        self._docs = docs

    def sort(self, field: str, direction: int):
        docs = sorted(self._docs, key=lambda doc: doc.get(field), reverse=direction < 0)
        return FakeCursor(docs)

    def limit(self, count: int):
        return FakeCursor(self._docs[: max(int(count), 0)])

    def __iter__(self):
        return iter(self._docs)


class FakeCollection:
    def __init__(self):
        self.docs: list[dict[str, Any]] = []
        self.idempotency_keys: set[str] = set()

    def insert_one(self, doc: dict[str, Any]):
        key = doc.get("idempotency_key")
        if key in self.idempotency_keys:
            raise DuplicateKeyError("duplicate idempotency key")
        self.idempotency_keys.add(key)
        self.docs.append(deepcopy(doc))
        return FakeInsertResult(doc.get("_id"))

    def find_one(self, query: dict[str, Any]):
        return deepcopy(next((doc for doc in self.docs if self._matches(doc, query)), None))

    def find(self, query: dict[str, Any]):
        return FakeCursor([deepcopy(doc) for doc in self.docs if self._matches(doc, query)])

    def find_one_and_update(self, query, update, *, return_document=None):
        del return_document
        for doc in self.docs:
            if self._matches(doc, query):
                doc.update(update.get("$set", {}))
                for key, value in update.get("$inc", {}).items():
                    doc[key] = int(doc.get(key) or 0) + int(value)
                return deepcopy(doc)
        return None

    @staticmethod
    def _matches(doc: dict[str, Any], query: dict[str, Any]) -> bool:
        return all(doc.get(key) == value for key, value in query.items())


def _repo() -> tuple[OutboxEventRepository, FakeCollection]:
    collection = FakeCollection()
    mongodb = SimpleNamespace(db={"outbox_events": collection}, auto_create_indexes=False)
    return OutboxEventRepository(mongodb), collection


def test_enqueue_is_idempotent_by_key():
    repo, collection = _repo()

    first = repo.enqueue(
        event_type="custom_tool.published",
        aggregate_type="custom_tool",
        aggregate_id="tool_1",
        business_id="biz_1",
        source="test",
        idempotency_key="tool_1:published",
    )
    replay = repo.enqueue(
        event_type="custom_tool.published",
        aggregate_type="custom_tool",
        aggregate_id="tool_1",
        business_id="biz_1",
        source="test",
        idempotency_key="tool_1:published",
    )

    assert first["_id"] == replay["_id"]
    assert len(collection.docs) == 1
    assert replay["schema_version"] == 1
    assert replay["status"] == "pending"


def test_claim_and_mark_publish_cycle():
    repo, _collection = _repo()
    event = repo.enqueue(
        event_type="document.uploaded",
        aggregate_type="document",
        aggregate_id="doc_1",
        business_id="biz_1",
        source="test",
        idempotency_key="doc_1:uploaded",
    )

    pending = repo.claim_pending(limit=10)
    published = repo.mark_published(event["_id"])

    assert [row["_id"] for row in pending] == [event["_id"]]
    assert published["status"] == "published"
    assert published["published_at"] is not None
