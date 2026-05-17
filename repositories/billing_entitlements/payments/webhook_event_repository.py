"""Billing repositories for Billing Entitlements payment records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.repositories import safe_create_index as _safe_create_index

from models.billing_entitlements.billing_models import (
    WebhookEventStatus,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mongo_payload(payload: dict[str, Any]) -> dict[str, Any]:
    clean = dict(payload)
    clean.pop("_id", None)
    return clean


class WebhookEventRepository:
    COLLECTION = "webhook_event_records"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("provider_event_id", 1), ("is_test", 1)], unique=True)
        _safe_create_index(self._collection, [("status", 1), ("received_at", -1)])
        _safe_create_index(self._collection, [("provider_order_id", 1), ("is_test", 1)])
        _safe_create_index(self._collection, [("provider_payment_id", 1), ("is_test", 1)])
        _safe_create_index(self._collection, [("provider_subscription_id", 1), ("is_test", 1)])

    def insert_received(self, event: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        payload = _mongo_payload(event)
        try:
            self._collection.insert_one(payload)
            return payload, True
        except DuplicateKeyError:
            existing = self._collection.find_one(
                {
                    "provider_event_id": payload["provider_event_id"],
                    "is_test": payload.get("is_test", True),
                }
            )
            return existing or payload, False

    def mark_processed(
        self,
        provider_event_id: str,
        *,
        is_test: bool,
        duration_ms: int | None = None,
    ) -> dict[str, Any] | None:
        now = _now()
        return self._collection.find_one_and_update(
            {"provider_event_id": provider_event_id, "is_test": is_test},
            {
                "$set": {
                    "status": WebhookEventStatus.PROCESSED.value,
                    "processed_at": now,
                    "duration_ms": duration_ms,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    def mark_failed(
        self,
        provider_event_id: str,
        *,
        is_test: bool,
        error: str,
        duration_ms: int | None = None,
    ) -> dict[str, Any] | None:
        now = _now()
        return self._collection.find_one_and_update(
            {"provider_event_id": provider_event_id, "is_test": is_test},
            {
                "$set": {
                    "status": WebhookEventStatus.FAILED.value,
                    "error_details": error[:1000],
                    "duration_ms": duration_ms,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
