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


class PaymentRecordRepository:
    COLLECTION = "payment_records"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(
            self._collection,
            [("provider_payment_id", 1), ("is_test", 1)],
            unique=True,
            partialFilterExpression={"provider_payment_id": {"$type": "string"}},
        )
        _safe_create_index(self._collection, [("business_id", 1), ("created_at", -1)])
        _safe_create_index(self._collection, [("provider_order_id", 1), ("is_test", 1)])
        _safe_create_index(self._collection, [("provider_subscription_id", 1), ("is_test", 1)])
        _safe_create_index(self._collection, [("status", 1), ("created_at", -1)])

    def upsert_by_provider_payment(self, provider_payment_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        payload = _mongo_payload(fields)
        payment_id = payload.pop("payment_id", None)
        created_at = payload.pop("created_at", now)
        return self._collection.find_one_and_update(
            {
                "provider_payment_id": provider_payment_id,
                "is_test": bool(payload.get("is_test", True)),
            },
            {
                "$set": {**payload, "updated_at": now},
                "$setOnInsert": {"payment_id": payment_id, "created_at": created_at},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )

    def find_by_provider_payment(self, provider_payment_id: str, *, is_test: bool) -> dict[str, Any] | None:
        return self._collection.find_one({"provider_payment_id": provider_payment_id, "is_test": is_test})

    def list_by_business(self, business_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        return list(self._collection.find({"business_id": business_id}).sort("created_at", -1).limit(limit))
