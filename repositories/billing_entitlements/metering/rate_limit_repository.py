"""Repositories for Billing Entitlements collections and counted resources."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError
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
        _safe_create_index(self._collection, [("business_id", 1), ("scope", 1), ("window_start", -1)])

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
            existing = self._collection.find_one({"window_key": window_key}, {"count": 1})
            return int((existing or {}).get("count") or 0)
        return int(doc.get("count") or 0)
