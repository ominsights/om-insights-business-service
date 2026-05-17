"""Billing repositories for Billing Entitlements payment records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.repositories import safe_create_index as _safe_create_index


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mongo_payload(payload: dict[str, Any]) -> dict[str, Any]:
    clean = dict(payload)
    clean.pop("_id", None)
    return clean


class BillingProfileRepository:
    COLLECTION = "billing_profiles"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("business_id", 1)], unique=True)

    def find_by_business(self, business_id: str) -> dict[str, Any] | None:
        return self._collection.find_one({"business_id": business_id})

    def upsert(self, business_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        payload = _mongo_payload(fields)
        payload.pop("business_id", None)
        created_at = payload.pop("created_at", now)
        payload.pop("updated_at", None)
        return self._collection.find_one_and_update(
            {"business_id": business_id},
            {
                "$set": {**payload, "business_id": business_id, "updated_at": now},
                "$setOnInsert": {"created_at": created_at},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
