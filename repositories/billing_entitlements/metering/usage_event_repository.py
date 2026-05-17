"""Usage event repository.

Stores the immutable usage ledger. This repository owns only
`usage_events`; summary rollups and resource counters have separate
repositories so Billing Entitlements persistence remains one collection per class.
"""

from __future__ import annotations

from typing import Any

from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import safe_create_index

from models.billing_entitlements.enums import ActionKey

logger = StructuredLogger.get_logger("business-service.billing-entitlements")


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


class UsageEventRepository:
    """Append-only usage events for idempotent plan metering."""

    COLLECTION = "usage_events"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        safe_create_index(
            self._collection,
            [("business_id", 1), ("action_key", 1), ("cycle_key", 1)],
        )
        safe_create_index(self._collection, [("business_id", 1), ("occurred_at", -1)])
        safe_create_index(
            self._collection,
            [("usage_idempotency_key", 1)],
            unique=True,
            partialFilterExpression={"usage_idempotency_key": {"$exists": True}},
        )

    def insert_once(self, event: dict[str, Any]) -> bool:
        """Insert one usage event; return False for an idempotent replay."""

        try:
            self._collection.insert_one(event)
        except DuplicateKeyError:
            if not event.get("usage_idempotency_key"):
                raise
            logger.info(
                "Usage event replay ignored by idempotency key",
                business_id=event.get("business_id"),
                action_key=_action_key_value(event.get("action_key")),
                cycle_key=event.get("cycle_key"),
            )
            return False
        return True
