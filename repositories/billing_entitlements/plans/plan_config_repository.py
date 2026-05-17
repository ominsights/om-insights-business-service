"""Repositories for Billing Entitlements collections and counted resources."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import safe_create_index as _safe_create_index

from models.billing_entitlements.enums import ActionKey

logger = StructuredLogger.get_logger("business-service.billing-entitlements")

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
