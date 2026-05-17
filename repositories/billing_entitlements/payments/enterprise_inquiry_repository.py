"""Billing repositories for Billing Entitlements payment records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.repositories import safe_create_index as _safe_create_index


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mongo_payload(payload: dict[str, Any]) -> dict[str, Any]:
    clean = dict(payload)
    clean.pop("_id", None)
    return clean


class EnterpriseInquiryRepository:
    COLLECTION = "enterprise_inquiries"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("enterprise_inquiry_id", 1)], unique=True)
        _safe_create_index(self._collection, [("business_id", 1), ("created_at", -1)])
        _safe_create_index(self._collection, [("status", 1), ("created_at", -1)])
        _safe_create_index(self._collection, [("work_email", 1), ("created_at", -1)])

    def create(self, inquiry: dict[str, Any]) -> dict[str, Any]:
        payload = _mongo_payload(inquiry)
        self._collection.insert_one(payload)
        return inquiry
