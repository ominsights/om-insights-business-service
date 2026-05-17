"""Usage summary repository.

Stores monthly/daily rollups derived from immutable usage events. Services
decide when to increment; this repository only owns the MongoDB update shape for
`usage_summaries`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.repositories import safe_create_index

from models.billing_entitlements.enums import ActionKey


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


class UsageSummaryRepository:
    """Current-cycle usage counters grouped by business and cycle key."""

    COLLECTION = "usage_summaries"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        safe_create_index(self._collection, [("business_id", 1), ("cycle_key", 1)], unique=True)

    def increment_for_event(self, event: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        action = _action_key_value(event["action_key"])
        return self._collection.find_one_and_update(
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
        return self._collection.find_one({"business_id": business_id, "cycle_key": cycle_key})
