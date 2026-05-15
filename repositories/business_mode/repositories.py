"""Repositories for Business Mode collections and counted resources."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError, OperationFailure
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from models.business_mode.enums import ActionKey

logger = StructuredLogger.get_logger("business-service.business-mode")

ACTIVE_MATTER_LIMIT_STATUSES = {"active", "stayed"}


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


def _stable_idempotency_hash(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_create_index(
    collection: Collection, keys: list[tuple[str, Any]] | str, **kwargs: Any
) -> None:
    try:
        collection.create_index(keys, **kwargs)
    except OperationFailure as exc:
        if exc.code in {85, 86}:  # IndexOptionsConflict / IndexKeySpecsConflict
            logger.warning(
                "Skipping existing MongoDB index conflict",
                collection=collection.name,
                keys=keys,
                error=str(exc),
            )
            return
        raise


class PlanConfigRepository:
    COLLECTION = "plan_configs"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("plan_code", 1)], unique=True)
        _safe_create_index(self._collection, [("is_active", 1), ("sort_order", 1)])

    def list_active(self) -> list[dict[str, Any]]:
        return list(self._collection.find({"is_active": True}).sort("sort_order", 1))

    def find_by_code(self, plan_code: str) -> dict[str, Any] | None:
        return self._collection.find_one({"plan_code": plan_code, "is_active": True})


class SubscriptionRepository:
    COLLECTION = "subscriptions"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("business_id", 1)], unique=True)
        _safe_create_index(self._collection, [("business_id", 1), ("status", 1)])

    def find_by_business(self, business_id: str) -> dict[str, Any] | None:
        return self._collection.find_one({"business_id": business_id})

    def upsert(self, business_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        update = {
            "$set": {**fields, "updated_at": now},
            "$setOnInsert": {"created_at": now},
        }
        return self._collection.find_one_and_update(
            {"business_id": business_id},
            update,
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )


class AccessGrantRepository:
    COLLECTION = "access_grants"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("grant_id", 1)], unique=True)
        _safe_create_index(self._collection, [("business_id", 1), ("expires_at", 1)])
        _safe_create_index(
            self._collection, [("business_id", 1), ("granted_to_user_id", 1)]
        )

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
            {
                "$set": {
                    "revoked_at": _now(),
                    "updated_at": _now(),
                    "revoked_by": revoked_by,
                }
            },
        )
        return result.modified_count == 1


class UsageRepository:
    EVENTS = "usage_events"
    SUMMARIES = "usage_summaries"
    RESOURCE_COUNTS = "business_mode_resource_counts"
    RESOURCE_EVENTS = "business_mode_resource_count_events"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._events: Collection = mongodb.db[self.EVENTS]
        self._summaries: Collection = mongodb.db[self.SUMMARIES]
        self._resource_counts: Collection = mongodb.db[self.RESOURCE_COUNTS]
        self._resource_events: Collection = mongodb.db[self.RESOURCE_EVENTS]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(
            self._events, [("business_id", 1), ("action_key", 1), ("cycle_key", 1)]
        )
        _safe_create_index(self._events, [("business_id", 1), ("occurred_at", -1)])
        _safe_create_index(
            self._events,
            [("usage_idempotency_key", 1)],
            unique=True,
            partialFilterExpression={"usage_idempotency_key": {"$exists": True}},
        )
        _safe_create_index(
            self._summaries, [("business_id", 1), ("cycle_key", 1)], unique=True
        )
        _safe_create_index(
            self._resource_counts, [("business_id", 1), ("resource", 1)], unique=True
        )
        _safe_create_index(self._resource_counts, [("expires_at", 1)])
        _safe_create_index(self._resource_events, [("idempotency_key", 1)], unique=True)
        _safe_create_index(
            self._resource_events,
            [("business_id", 1), ("resource", 1), ("created_at", -1)],
        )

    def insert_event_and_increment(self, event: dict[str, Any]) -> dict[str, Any]:
        try:
            self._events.insert_one(event)
        except DuplicateKeyError:
            if not event.get("usage_idempotency_key"):
                raise
            logger.info(
                "Usage event replay ignored by idempotency key",
                business_id=event.get("business_id"),
                action_key=_action_key_value(event.get("action_key")),
                cycle_key=event.get("cycle_key"),
            )
            return self.get_summary(event["business_id"], event["cycle_key"]) or {}
        now = _now()
        action = _action_key_value(event["action_key"])
        return self._summaries.find_one_and_update(
            {"business_id": event["business_id"], "cycle_key": event["cycle_key"]},
            {
                "$inc": {
                    f"counters.{action}": 1,
                    f"cost_units.{action}": int(event.get("cost_units") or 0),
                },
                "$set": {"updated_at": now},
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )

    def get_summary(self, business_id: str, cycle_key: str) -> dict[str, Any] | None:
        return self._summaries.find_one(
            {"business_id": business_id, "cycle_key": cycle_key}
        )

    def count_active_matters(self, business_id: str) -> int:
        count = self.get_resource_count(business_id, "active_matters")
        repaired = self._direct_matter_usage(business_id)["active_matters"]
        if count == repaired:
            return count
        self.set_resource_count(
            business_id=business_id,
            resource="active_matters",
            count=repaired,
            source="repair_direct_matter_usage",
        )
        return repaired

    def count_linked_matter_documents(self, business_id: str) -> int:
        return self.matter_usage(business_id)["linked_documents"]

    def matter_usage(self, business_id: str) -> dict[str, int]:
        direct = self._direct_matter_usage(business_id)
        count = self.get_resource_count(business_id, "active_matters")
        if count != direct["active_matters"]:
            self.set_resource_count(
                business_id=business_id,
                resource="active_matters",
                count=direct["active_matters"],
                source="repair_direct_matter_usage",
            )
        return direct

    def _direct_matter_usage(self, business_id: str) -> dict[str, int]:
        collection = self._mongodb.db["vertical_legal_matters"]
        pipeline = [
            {
                "$match": {
                    "business_id": business_id,
                    "is_active": True,
                    "status": {"$in": sorted(ACTIVE_MATTER_LIMIT_STATUSES)},
                }
            },
            {
                "$group": {
                    "_id": None,
                    "active_matters": {"$sum": 1},
                    "linked_documents": {
                        "$sum": {"$size": {"$ifNull": ["$linked_document_ids", []]}}
                    },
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
            {
                "$group": {
                    "_id": None,
                    "count": {"$sum": 1},
                    "bytes": {"$sum": "$size_bytes"},
                }
            },
        ]
        result = list(collection.aggregate(pipeline))
        if not result:
            return {"count": 0, "bytes": 0}
        return {"count": int(result[0]["count"]), "bytes": int(result[0]["bytes"] or 0)}

    def count_kb_entries(self, business_id: str) -> int:
        return self._mongodb.db["knowledge_base_entries"].count_documents(
            {
                "business_id": business_id,
                "status": "active",
                "is_active": {"$ne": False},
            }
        )

    def count_custom_tools(self, business_id: str) -> int:
        count = self.get_resource_count(business_id, "custom_tools")
        repaired = self._direct_custom_tool_count(business_id)
        if count == repaired:
            return count
        self.set_resource_count(
            business_id=business_id,
            resource="custom_tools",
            count=repaired,
            source="repair_direct_custom_tool_count",
        )
        return repaired

    def _direct_custom_tool_count(self, business_id: str) -> int:
        count = self._mongodb.client["mcp-server"]["tools"].count_documents(
            {"business_id": business_id, "created_by": {"$ne": "system"}}
        )
        return int(count)

    def get_resource_count(self, business_id: str, resource: str) -> int | None:
        doc = self._resource_counts.find_one(
            {"business_id": business_id, "resource": resource}
        )
        if not doc:
            return None
        if doc.get("expires_at") is not None:
            return None
        return int(doc.get("count") or 0)

    def set_resource_count(
        self, *, business_id: str, resource: str, count: int, source: str
    ) -> dict[str, Any]:
        now = _now()
        return self._resource_counts.find_one_and_update(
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
            self._resource_events.insert_one(event)
        except DuplicateKeyError:
            current = self._resource_counts.find_one(
                {"business_id": business_id, "resource": resource}
            )
            return current or self.set_resource_count(
                business_id=business_id,
                resource=resource,
                count=0,
                source="idempotent_duplicate_default",
            )

        updated = self._resource_counts.find_one_and_update(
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

    def mark_over_limit_matters(self, business_id: str, keep_limit: int) -> int:
        collection = self._mongodb.db["vertical_legal_matters"]
        cursor = (
            collection.find(
                {
                    "business_id": business_id,
                    "is_active": True,
                    "status": {"$in": sorted(ACTIVE_MATTER_LIMIT_STATUSES)},
                },
                {"matter_id": 1},
            )
            .sort([("next_date_sort", 1), ("updated_at", -1)])
            .skip(max(keep_limit, 0))
        )
        matter_ids = [doc["matter_id"] for doc in cursor if doc.get("matter_id")]
        if not matter_ids:
            active_count = collection.count_documents(
                {
                    "business_id": business_id,
                    "is_active": True,
                    "status": {"$in": sorted(ACTIVE_MATTER_LIMIT_STATUSES)},
                }
            )
            self.set_resource_count(
                business_id=business_id,
                resource="active_matters",
                count=active_count,
                source="mark_over_limit_matters",
            )
            return 0
        modified_count = 0
        now = _now()
        for matter_status in sorted(ACTIVE_MATTER_LIMIT_STATUSES):
            result = collection.update_many(
                {
                    "business_id": business_id,
                    "matter_id": {"$in": matter_ids},
                    "status": matter_status,
                },
                {
                    "$set": {
                        "status": "inactive_over_limit",
                        "plan_locked_from_status": matter_status,
                        "plan_locked_at": now,
                        "updated_at": now,
                    }
                },
            )
            modified_count += int(result.modified_count)
        active_count = collection.count_documents(
            {
                "business_id": business_id,
                "is_active": True,
                "status": {"$in": sorted(ACTIVE_MATTER_LIMIT_STATUSES)},
            }
        )
        self.set_resource_count(
            business_id=business_id,
            resource="active_matters",
            count=active_count,
            source="mark_over_limit_matters",
        )
        return modified_count

    def restore_over_limit_matters(self, business_id: str, target_limit: int) -> int:
        collection = self._mongodb.db["vertical_legal_matters"]
        if target_limit == -1:
            slots = None
            active_count = collection.count_documents(
                {
                    "business_id": business_id,
                    "is_active": True,
                    "status": {"$in": sorted(ACTIVE_MATTER_LIMIT_STATUSES)},
                }
            )
        else:
            active_count = collection.count_documents(
                {
                    "business_id": business_id,
                    "is_active": True,
                    "status": {"$in": sorted(ACTIVE_MATTER_LIMIT_STATUSES)},
                }
            )
            slots = max(int(target_limit) - int(active_count), 0)
            if slots == 0:
                return 0
        cursor = collection.find(
            {
                "business_id": business_id,
                "is_active": True,
                "status": "inactive_over_limit",
            },
            {"matter_id": 1},
        ).sort([("next_date_sort", 1), ("updated_at", -1)])
        if slots is not None:
            cursor = cursor.limit(slots)
        matter_ids = [doc["matter_id"] for doc in cursor if doc.get("matter_id")]
        if not matter_ids:
            self.set_resource_count(
                business_id=business_id,
                resource="active_matters",
                count=active_count,
                source="restore_over_limit_matters",
            )
            return 0
        now = _now()
        stayed_result = collection.update_many(
            {
                "business_id": business_id,
                "matter_id": {"$in": matter_ids},
                "status": "inactive_over_limit",
                "plan_locked_from_status": "stayed",
            },
            {
                "$set": {"status": "stayed", "updated_at": now},
                "$unset": {"plan_locked_from_status": "", "plan_locked_at": ""},
            },
        )
        active_result = collection.update_many(
            {
                "business_id": business_id,
                "matter_id": {"$in": matter_ids},
                "status": "inactive_over_limit",
                "plan_locked_from_status": {"$ne": "stayed"},
            },
            {
                "$set": {"status": "active", "updated_at": now},
                "$unset": {"plan_locked_from_status": "", "plan_locked_at": ""},
            },
        )
        restored_count = int(stayed_result.modified_count) + int(
            active_result.modified_count
        )
        self.set_resource_count(
            business_id=business_id,
            resource="active_matters",
            count=int(active_count) + restored_count,
            source="restore_over_limit_matters",
        )
        return restored_count

    def deactivate_over_limit_kb_entries(
        self, business_id: str, keep_limit: int
    ) -> int:
        collection = self._mongodb.db["knowledge_base_entries"]
        cursor = (
            collection.find(
                {
                    "business_id": business_id,
                    "status": "active",
                    "is_active": {"$ne": False},
                },
                {"entry_id": 1},
            )
            .sort([("updated_at", -1)])
            .skip(max(keep_limit, 0))
        )
        entry_ids = [doc["entry_id"] for doc in cursor if doc.get("entry_id")]
        if not entry_ids:
            return 0
        result = collection.update_many(
            {"business_id": business_id, "entry_id": {"$in": entry_ids}},
            {
                "$set": {
                    "is_active": False,
                    "status": "archived",
                    "disabled_by_plan": True,
                    "updated_at": _now(),
                }
            },
        )
        return result.modified_count

    def restore_over_limit_kb_entries(self, business_id: str, target_limit: int) -> int:
        collection = self._mongodb.db["knowledge_base_entries"]
        active_count = collection.count_documents(
            {
                "business_id": business_id,
                "status": "active",
                "is_active": {"$ne": False},
            }
        )
        if target_limit != -1:
            slots = max(int(target_limit) - int(active_count), 0)
            if slots == 0:
                return 0
        else:
            slots = None
        cursor = collection.find(
            {"business_id": business_id, "is_active": False, "disabled_by_plan": True},
            {"entry_id": 1},
        ).sort([("updated_at", -1)])
        if slots is not None:
            cursor = cursor.limit(slots)
        entry_ids = [doc["entry_id"] for doc in cursor if doc.get("entry_id")]
        if not entry_ids:
            return 0
        result = collection.update_many(
            {
                "business_id": business_id,
                "entry_id": {"$in": entry_ids},
                "is_active": False,
                "disabled_by_plan": True,
            },
            {
                "$set": {"is_active": True, "status": "active", "updated_at": _now()},
                "$unset": {"disabled_by_plan": ""},
            },
        )
        return result.modified_count

    def deactivate_over_limit_custom_tools(
        self, business_id: str, keep_limit: int
    ) -> int:
        collection = self._mongodb.client["mcp-server"]["tools"]
        cursor = (
            collection.find(
                {
                    "business_id": business_id,
                    "created_by": {"$ne": "system"},
                    "enabled": {"$ne": False},
                },
                {"_id": 1},
            )
            .sort([("updated_at", -1), ("created_at", -1)])
            .skip(max(keep_limit, 0))
        )
        tool_ids = [doc["_id"] for doc in cursor if doc.get("_id")]
        if not tool_ids:
            self.set_resource_count(
                business_id=business_id,
                resource="custom_tools",
                count=self._direct_custom_tool_count(business_id),
                source="deactivate_over_limit_custom_tools",
            )
            return 0
        result = collection.update_many(
            {
                "business_id": business_id,
                "_id": {"$in": tool_ids},
                "created_by": {"$ne": "system"},
            },
            {
                "$set": {
                    "enabled": False,
                    "disabled_by_plan": True,
                    "updated_at": _now(),
                }
            },
        )
        self.set_resource_count(
            business_id=business_id,
            resource="custom_tools",
            count=self._direct_custom_tool_count(business_id),
            source="deactivate_over_limit_custom_tools",
        )
        return result.modified_count

    def restore_over_limit_custom_tools(
        self, business_id: str, target_limit: int
    ) -> int:
        collection = self._mongodb.client["mcp-server"]["tools"]
        if target_limit == -1:
            slots = None
        else:
            enabled_count = collection.count_documents(
                {
                    "business_id": business_id,
                    "created_by": {"$ne": "system"},
                    "enabled": {"$ne": False},
                }
            )
            slots = max(int(target_limit) - int(enabled_count), 0)
            if slots == 0:
                return 0
        cursor = collection.find(
            {
                "business_id": business_id,
                "created_by": {"$ne": "system"},
                "enabled": False,
                "disabled_by_plan": True,
            },
            {"_id": 1},
        ).sort([("updated_at", -1), ("created_at", -1)])
        if slots is not None:
            cursor = cursor.limit(slots)
        tool_ids = [doc["_id"] for doc in cursor if doc.get("_id")]
        if not tool_ids:
            return 0
        result = collection.update_many(
            {
                "business_id": business_id,
                "_id": {"$in": tool_ids},
                "created_by": {"$ne": "system"},
            },
            {
                "$set": {
                    "enabled": True,
                    "updated_at": _now(),
                },
                "$unset": {"disabled_by_plan": ""},
            },
        )
        self.set_resource_count(
            business_id=business_id,
            resource="custom_tools",
            count=self._direct_custom_tool_count(business_id),
            source="restore_over_limit_custom_tools",
        )
        return result.modified_count


class RateLimitRepository:
    COLLECTION = "rate_limit_windows"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("window_key", 1)], unique=True)
        _safe_create_index(self._collection, [("expires_at", 1)], expireAfterSeconds=0)
        _safe_create_index(
            self._collection, [("business_id", 1), ("scope", 1), ("window_start", -1)]
        )

    def increment_window(
        self,
        *,
        window_key: str,
        business_id: str,
        user_id: str | None,
        scope: str,
        window_start: datetime,
        expires_at: datetime,
        idempotency_key: str | None = None,
    ) -> int:
        idempotency_hash = _stable_idempotency_hash(idempotency_key)
        update = {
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
        }
        query: dict[str, Any] = {"window_key": window_key}
        if idempotency_hash:
            query["idempotency_keys"] = {"$ne": idempotency_hash}
            update["$addToSet"] = {"idempotency_keys": idempotency_hash}
        try:
            doc = self._collection.find_one_and_update(
                query,
                update,
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            doc = self._collection.find_one_and_update(
                query,
                update,
                upsert=False,
                return_document=ReturnDocument.AFTER,
            )
        if doc is None:
            existing = self._collection.find_one(
                {"window_key": window_key}, {"count": 1}
            )
            return int((existing or {}).get("count") or 0)
        return int(doc.get("count") or 0)
