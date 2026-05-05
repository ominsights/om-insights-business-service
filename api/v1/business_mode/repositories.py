"""Repositories for Business Mode collections and counted resources."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.collection import Collection

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from .enums import ActionKey

logger = StructuredLogger.get_logger("business-service.business-mode")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _action_key_value(value: Any) -> str:
    if isinstance(value, ActionKey):
        return value.value
    raw = str(value)
    if raw.startswith("ActionKey."):
        name = raw.split(".", 1)[1]
        for action in ActionKey:
            if name.lower() == action.name.lower():
                return action.value
    return raw


class PlanConfigRepository:
    COLLECTION = "plan_configs"

    def __init__(self, mongodb: MongoDBAdapter):
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index([("plan_code", 1)], unique=True)
        self._collection.create_index([("is_active", 1), ("sort_order", 1)])

    def list_active(self) -> list[dict[str, Any]]:
        return list(self._collection.find({"is_active": True}).sort("sort_order", 1))

    def find_by_code(self, plan_code: str) -> dict[str, Any] | None:
        return self._collection.find_one({"plan_code": plan_code, "is_active": True})


class SubscriptionRepository:
    COLLECTION = "subscriptions"

    def __init__(self, mongodb: MongoDBAdapter):
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index([("business_id", 1)], unique=True)
        self._collection.create_index([("business_id", 1), ("status", 1)])

    def find_by_business(self, business_id: str) -> dict[str, Any] | None:
        return self._collection.find_one({"business_id": business_id})

    def upsert(self, business_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        update = {"$set": {**fields, "updated_at": now}, "$setOnInsert": {"created_at": now}}
        return self._collection.find_one_and_update(
            {"business_id": business_id},
            update,
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )


class AccessGrantRepository:
    COLLECTION = "access_grants"

    def __init__(self, mongodb: MongoDBAdapter):
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index([("grant_id", 1)], unique=True)
        self._collection.create_index([("business_id", 1), ("expires_at", 1)])
        self._collection.create_index([("business_id", 1), ("granted_to_user_id", 1)])

    def create(self, grant: dict[str, Any]) -> dict[str, Any]:
        self._collection.insert_one(grant)
        return grant

    def find_active(
        self,
        business_id: str,
        *,
        user_id: str | None = None,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        current = now or _now()
        user_filter: list[dict[str, Any]] = [{"granted_to_user_id": None}]
        if user_id:
            user_filter.append({"granted_to_user_id": user_id})
        return list(
            self._collection.find(
                {
                    "business_id": business_id,
                    "starts_at": {"$lte": current},
                    "expires_at": {"$gt": current},
                    "revoked_at": None,
                    "$or": user_filter,
                }
            ).sort([("expires_at", -1), ("updated_at", -1)])
        )

    def revoke(self, business_id: str, grant_id: str, revoked_by: str) -> bool:
        result = self._collection.update_one(
            {"business_id": business_id, "grant_id": grant_id, "revoked_at": None},
            {"$set": {"revoked_at": _now(), "updated_at": _now(), "revoked_by": revoked_by}},
        )
        return result.modified_count == 1


class UsageRepository:
    EVENTS = "usage_events"
    SUMMARIES = "usage_summaries"
    RESOURCE_COUNTS = "business_mode_resource_counts"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._events: Collection = mongodb.db[self.EVENTS]
        self._summaries: Collection = mongodb.db[self.SUMMARIES]
        self._resource_counts: Collection = mongodb.db[self.RESOURCE_COUNTS]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._events.create_index([("business_id", 1), ("action_key", 1), ("cycle_key", 1)])
        self._events.create_index([("business_id", 1), ("occurred_at", -1)])
        self._summaries.create_index([("business_id", 1), ("cycle_key", 1)], unique=True)
        self._resource_counts.create_index([("business_id", 1), ("resource", 1)], unique=True)
        self._resource_counts.create_index([("expires_at", 1)])

    def insert_event_and_increment(self, event: dict[str, Any]) -> dict[str, Any]:
        self._events.insert_one(event)
        now = _now()
        action = _action_key_value(event["action_key"])
        return self._summaries.find_one_and_update(
            {"business_id": event["business_id"], "cycle_key": event["cycle_key"]},
            {
                "$inc": {f"counters.{action}": 1, f"cost_units.{action}": int(event.get("cost_units") or 0)},
                "$set": {"updated_at": now},
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )

    def get_summary(self, business_id: str, cycle_key: str) -> dict[str, Any] | None:
        return self._summaries.find_one({"business_id": business_id, "cycle_key": cycle_key})

    def count_active_matters(self, business_id: str) -> int:
        return self.matter_usage(business_id)["active_matters"]

    def count_linked_matter_documents(self, business_id: str) -> int:
        return self.matter_usage(business_id)["linked_documents"]

    def matter_usage(self, business_id: str) -> dict[str, int]:
        collection = self._mongodb.db["vertical_legal_matters"]
        pipeline = [
            {
                "$match": {
                    "business_id": business_id,
                    "is_active": True,
                    "status": {"$ne": "inactive_over_limit"},
                }
            },
            {
                "$group": {
                    "_id": None,
                    "active_matters": {"$sum": 1},
                    "linked_documents": {"$sum": {"$size": {"$ifNull": ["$linked_document_ids", []]}}},
                }
            },
        ]
        result = list(collection.aggregate(pipeline))
        if not result:
            return {"active_matters": 0, "linked_documents": 0}
        return {
            "active_matters": int(result[0].get("active_matters") or 0),
            "linked_documents": int(result[0].get("linked_documents") or 0),
        }

    def document_usage(self, business_id: str) -> dict[str, int]:
        collection = self._mongodb.db["documents"]
        pipeline = [
            {"$match": {"business_id": business_id}},
            {"$group": {"_id": None, "count": {"$sum": 1}, "bytes": {"$sum": "$size_bytes"}}},
        ]
        result = list(collection.aggregate(pipeline))
        return {"count": int(result[0]["count"]), "bytes": int(result[0]["bytes"] or 0)} if result else {"count": 0, "bytes": 0}

    def count_kb_entries(self, business_id: str) -> int:
        return self._mongodb.db["knowledge_base_entries"].count_documents(
            {"business_id": business_id, "is_active": {"$ne": False}}
        )

    def count_custom_tools(self, business_id: str) -> int:
        now = _now()
        cached = self._resource_counts.find_one(
            {"business_id": business_id, "resource": "custom_tools", "expires_at": {"$gt": now}}
        )
        if cached:
            return int(cached.get("count") or 0)

        count = self._mongodb.client["mcp-server"]["tools"].count_documents(
            {"business_id": business_id, "created_by": {"$ne": "system"}}
        )
        self._resource_counts.update_one(
            {"business_id": business_id, "resource": "custom_tools"},
            {
                "$set": {
                    "count": int(count),
                    "expires_at": now + timedelta(seconds=60),
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
        )
        return int(count)

    def mark_over_limit_matters(self, business_id: str, keep_limit: int) -> int:
        collection = self._mongodb.db["vertical_legal_matters"]
        cursor = (
            collection.find(
                {
                    "business_id": business_id,
                    "is_active": True,
                    "status": {"$ne": "inactive_over_limit"},
                },
                {"matter_id": 1},
            )
            .sort([("next_date_sort", 1), ("updated_at", -1)])
            .skip(max(keep_limit, 0))
        )
        matter_ids = [doc["matter_id"] for doc in cursor if doc.get("matter_id")]
        if not matter_ids:
            return 0
        result = collection.update_many(
            {"business_id": business_id, "matter_id": {"$in": matter_ids}},
            {"$set": {"status": "inactive_over_limit", "updated_at": _now()}},
        )
        return result.modified_count

    def deactivate_over_limit_kb_entries(self, business_id: str, keep_limit: int) -> int:
        collection = self._mongodb.db["knowledge_base_entries"]
        cursor = (
            collection.find({"business_id": business_id, "is_active": {"$ne": False}}, {"entry_id": 1})
            .sort([("updated_at", -1)])
            .skip(max(keep_limit, 0))
        )
        entry_ids = [doc["entry_id"] for doc in cursor if doc.get("entry_id")]
        if not entry_ids:
            return 0
        result = collection.update_many(
            {"business_id": business_id, "entry_id": {"$in": entry_ids}},
            {"$set": {"is_active": False, "updated_at": _now()}},
        )
        return result.modified_count


class RateLimitRepository:
    COLLECTION = "rate_limit_windows"

    def __init__(self, mongodb: MongoDBAdapter):
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index([("window_key", 1)], unique=True)
        self._collection.create_index([("expires_at", 1)], expireAfterSeconds=0)
        self._collection.create_index([("business_id", 1), ("scope", 1), ("window_start", -1)])

    def increment_window(
        self,
        *,
        window_key: str,
        business_id: str,
        user_id: str | None,
        scope: str,
        window_start: datetime,
        expires_at: datetime,
    ) -> int:
        doc = self._collection.find_one_and_update(
            {"window_key": window_key},
            {
                "$inc": {"count": 1},
                "$set": {"updated_at": _now()},
                "$setOnInsert": {
                    "business_id": business_id,
                    "user_id": user_id,
                    "scope": scope,
                    "window_start": window_start,
                    "expires_at": expires_at,
                    "created_at": _now(),
                },
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return int(doc.get("count") or 0)
