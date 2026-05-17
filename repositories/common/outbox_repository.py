"""Durable outbox repository for future service/event boundaries.

Today Business Service is a modular monolith. The outbox gives us a small,
idempotent place to record cross-boundary facts now, before we introduce an
EventBridge/SQS/Kafka relay. Future microservices should consume from a relay,
not by reading another domain's primary collections.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.repositories import safe_create_index


def _now() -> datetime:
    return datetime.now(timezone.utc)


class OutboxEventRepository:
    """Persistence boundary for staged cross-service events."""

    COLLECTION = "outbox_events"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        safe_create_index(self._collection, [("idempotency_key", 1)], unique=True)
        safe_create_index(self._collection, [("status", 1), ("created_at", 1)])
        safe_create_index(self._collection, [("business_id", 1), ("event_type", 1), ("created_at", -1)])
        safe_create_index(self._collection, [("aggregate_type", 1), ("aggregate_id", 1), ("created_at", -1)])

    def enqueue(
        self,
        *,
        event_type: str,
        aggregate_type: str,
        aggregate_id: str,
        source: str,
        idempotency_key: str,
        schema_version: int = 1,
        business_id: str | None = None,
        payload: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert a pending outbox event, returning the existing event on replay."""

        now = _now()
        doc = {
            "_id": f"outbox_{uuid4().hex}",
            "event_type": event_type,
            "aggregate_type": aggregate_type,
            "aggregate_id": aggregate_id,
            "business_id": business_id,
            "source": source,
            "idempotency_key": idempotency_key,
            "schema_version": max(int(schema_version), 1),
            "payload": payload or {},
            "metadata": metadata or {},
            "status": "pending",
            "attempts": 0,
            "created_at": now,
            "updated_at": now,
            "published_at": None,
            "last_error": None,
        }
        try:
            self._collection.insert_one(doc)
            return doc
        except DuplicateKeyError:
            existing = self._collection.find_one({"idempotency_key": idempotency_key})
            if existing:
                return existing
            raise

    def claim_pending(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """Return pending events for a future relay without mutating ownership state."""

        cursor = self._collection.find({"status": "pending"}).sort("created_at", 1).limit(max(int(limit), 0))
        return list(cursor)

    def mark_published(self, event_id: str) -> dict[str, Any] | None:
        """Mark one event as published by the future relay."""

        now = _now()
        return self._collection.find_one_and_update(
            {"_id": event_id},
            {
                "$set": {
                    "status": "published",
                    "published_at": now,
                    "updated_at": now,
                    "last_error": None,
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    def mark_failed(self, event_id: str, *, error: str) -> dict[str, Any] | None:
        """Record a failed publish attempt while keeping the event replayable."""

        now = _now()
        return self._collection.find_one_and_update(
            {"_id": event_id},
            {
                "$inc": {"attempts": 1},
                "$set": {
                    "status": "pending",
                    "updated_at": now,
                    "last_error": str(error)[:500],
                },
            },
            return_document=ReturnDocument.AFTER,
        )
