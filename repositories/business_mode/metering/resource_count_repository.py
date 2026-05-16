"""Pre-computed resource counter repository.

Business Mode entitlement reads must use this collection instead of querying
Legal, Knowledge Base, Documents, or MCP directly. Owning services push deltas
through `BusinessModeResourceCounterService`, and this repository stores the
durable count plus an idempotent event ledger.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.repositories import safe_create_index


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ResourceCountRepository:
    """Durable per-business counts for entitlement-limited resources."""

    COUNTS = "business_mode_resource_counts"
    EVENTS = "business_mode_resource_count_events"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._counts: Collection = mongodb.db[self.COUNTS]
        self._events: Collection = mongodb.db[self.EVENTS]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        safe_create_index(self._counts, [("business_id", 1), ("resource", 1)], unique=True)
        safe_create_index(self._counts, [("expires_at", 1)])
        safe_create_index(self._events, [("idempotency_key", 1)], unique=True)
        safe_create_index(
            self._events,
            [("business_id", 1), ("resource", 1), ("created_at", -1)],
        )

    def get_resource_count(self, business_id: str, resource: str) -> int | None:
        doc = self._counts.find_one({"business_id": business_id, "resource": resource})
        if not doc or doc.get("expires_at") is not None:
            return None
        return int(doc.get("count") or 0)

    def count_resource(self, business_id: str, resource: str) -> int:
        return int(self.get_resource_count(business_id, resource) or 0)

    def count_active_matters(self, business_id: str) -> int:
        return self.count_resource(business_id, "active_matters")

    def count_kb_entries(self, business_id: str) -> int:
        return self.count_resource(business_id, "kb_entries")

    def count_custom_tools(self, business_id: str) -> int:
        return self.count_resource(business_id, "custom_tools")

    def count_linked_matter_documents(self, business_id: str) -> int:
        return self.count_resource(business_id, "linked_documents")

    def matter_usage(self, business_id: str) -> dict[str, int]:
        return {
            "active_matters": self.count_resource(business_id, "active_matters"),
            "linked_documents": self.count_resource(business_id, "linked_documents"),
        }

    def document_usage(self, business_id: str) -> dict[str, int]:
        return {
            "count": self.count_resource(business_id, "linked_documents"),
            "bytes": self.count_resource(business_id, "storage_bytes"),
        }

    def set_resource_count(self, *, business_id: str, resource: str, count: int, source: str) -> dict[str, Any]:
        now = _now()
        return self._counts.find_one_and_update(
            {"business_id": business_id, "resource": resource},
            {
                "$set": {
                    "count": max(int(count), 0),
                    "source": source,
                    "updated_at": now,
                },
                "$unset": {"expires_at": ""},
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )

    def record_resource_delta(
        self,
        *,
        business_id: str,
        resource: str,
        delta: int,
        source: str,
        idempotency_key: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = _now()
        event = {
            "business_id": business_id,
            "resource": resource,
            "delta": int(delta),
            "source": source,
            "idempotency_key": idempotency_key,
            "metadata": metadata or {},
            "created_at": now,
        }
        try:
            self._events.insert_one(event)
        except DuplicateKeyError:
            current = self._counts.find_one({"business_id": business_id, "resource": resource})
            return current or self.set_resource_count(
                business_id=business_id,
                resource=resource,
                count=0,
                source="idempotent_duplicate_default",
            )

        updated = self._counts.find_one_and_update(
            {"business_id": business_id, "resource": resource},
            {
                "$inc": {"count": int(delta)},
                "$set": {"source": source, "updated_at": now},
                "$unset": {"expires_at": ""},
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        if int(updated.get("count") or 0) < 0:
            return self.set_resource_count(
                business_id=business_id,
                resource=resource,
                count=0,
                source=f"{source}:clamped",
            )
        return updated
