"""Billing repositories for Billing Entitlements payment records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.repositories import safe_create_index as _safe_create_index

from models.billing_entitlements.billing_models import (
    PlanChangeRequestStatus,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mongo_payload(payload: dict[str, Any]) -> dict[str, Any]:
    clean = dict(payload)
    clean.pop("_id", None)
    return clean


class PlanChangeRequestRepository:
    COLLECTION = "plan_change_requests"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(self._collection, [("plan_change_request_id", 1)], unique=True)
        _safe_create_index(self._collection, [("business_id", 1), ("status", 1), ("requested_at", -1)])
        _safe_create_index(self._collection, [("business_id", 1), ("request_type", 1), ("status", 1)])
        _safe_create_index(self._collection, [("effective_at", 1)])

    def find_pending_downgrade(self, business_id: str) -> dict[str, Any] | None:
        return self._collection.find_one(
            {
                "business_id": business_id,
                "request_type": "downgrade",
                "status": PlanChangeRequestStatus.PENDING.value,
            },
            sort=[("requested_at", -1)],
        )

    def create(self, request: dict[str, Any]) -> dict[str, Any]:
        payload = _mongo_payload(request)
        self._collection.insert_one(payload)
        return request

    def supersede_pending_downgrades(self, business_id: str, *, superseded_by: str | None = None) -> int:
        now = _now()
        result = self._collection.update_many(
            {
                "business_id": business_id,
                "request_type": "downgrade",
                "status": PlanChangeRequestStatus.PENDING.value,
            },
            {
                "$set": {
                    "status": PlanChangeRequestStatus.SUPERSEDED.value,
                    "handled_at": now,
                    "updated_at": now,
                    "note": (f"Superseded by {superseded_by}" if superseded_by else "Superseded by newer request"),
                }
            },
        )
        return int(result.modified_count)
