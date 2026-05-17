"""Billing repositories for Billing Entitlements payment records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.repositories import safe_create_index as _safe_create_index


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mongo_payload(payload: dict[str, Any]) -> dict[str, Any]:
    clean = dict(payload)
    clean.pop("_id", None)
    return clean


class InvoiceRecordRepository:
    COLLECTION = "invoice_records"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("invoice_id", 1)], unique=True)
        _safe_create_index(self._collection, [("business_id", 1), ("issued_at", -1)])
        _safe_create_index(self._collection, [("payment_id", 1)], unique=True)

    def create(self, invoice: dict[str, Any]) -> dict[str, Any]:
        payload = _mongo_payload(invoice)
        existing = self._collection.find_one({"payment_id": payload["payment_id"]})
        if existing:
            return existing
        try:
            self._collection.insert_one(payload)
            return invoice
        except DuplicateKeyError:
            return self._collection.find_one({"payment_id": payload["payment_id"]}) or invoice

    def list_by_business(self, business_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        return list(self._collection.find({"business_id": business_id}).sort("issued_at", -1).limit(limit))
