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


class CheckoutIntentRepository:
    COLLECTION = "checkout_intents"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("idempotency_key", 1), ("is_test", 1)], unique=True)
        _safe_create_index(self._collection, [("business_id", 1), ("status", 1), ("created_at", -1)])
        _safe_create_index(
            self._collection,
            [
                ("business_id", 1),
                ("plan_code", 1),
                ("billing_cycle", 1),
                ("is_test", 1),
                ("status", 1),
                ("created_at", -1),
            ],
        )
        _safe_create_index(self._collection, [("provider_order_id", 1), ("is_test", 1)])
        _safe_create_index(self._collection, [("provider_subscription_id", 1), ("is_test", 1)])
        _safe_create_index(self._collection, [("expires_at", 1)])

    def find_open_by_key(self, idempotency_key: str, *, is_test: bool, now: datetime) -> dict[str, Any] | None:
        return self._collection.find_one(
            {
                "idempotency_key": idempotency_key,
                "is_test": is_test,
                "status": {"$in": ["created", "opened"]},
                "expires_at": {"$gt": now},
            }
        )

    def find_any_by_key(self, idempotency_key: str, *, is_test: bool) -> dict[str, Any] | None:
        return self._collection.find_one({"idempotency_key": idempotency_key, "is_test": is_test})

    def find_open_for_request(
        self,
        *,
        business_id: str,
        plan_code: str,
        billing_cycle: str,
        is_test: bool,
        now: datetime,
    ) -> dict[str, Any] | None:
        return self._collection.find_one(
            {
                "business_id": business_id,
                "plan_code": plan_code,
                "billing_cycle": billing_cycle,
                "is_test": is_test,
                "status": {"$in": ["created", "opened"]},
                "expires_at": {"$gt": now},
            },
            sort=[("created_at", -1)],
        )

    def create(self, intent: dict[str, Any]) -> dict[str, Any]:
        self._collection.insert_one(_mongo_payload(intent))
        return intent

    def find_by_provider_order(self, provider_order_id: str, *, is_test: bool) -> dict[str, Any] | None:
        return self._collection.find_one({"provider_order_id": provider_order_id, "is_test": is_test})

    def mark_status(
        self,
        checkout_intent_id: str,
        status: str,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        now = _now()
        update = {"$set": {**(fields or {}), "status": status, "updated_at": now}}
        return self._collection.find_one_and_update(
            {"checkout_intent_id": checkout_intent_id},
            update,
            return_document=ReturnDocument.AFTER,
        )
