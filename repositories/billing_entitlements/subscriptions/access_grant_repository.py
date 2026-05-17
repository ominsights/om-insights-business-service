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
        _safe_create_index(self._collection, [("business_id", 1), ("granted_to_user_id", 1)])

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
