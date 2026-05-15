"""Billing repositories for Business Mode payment records."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymongo import ReturnDocument
from pymongo.collection import Collection
from pymongo.errors import DuplicateKeyError, OperationFailure
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.business_mode.billing_models import (
    PlanChangeRequestStatus,
    WebhookEventStatus,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mongo_payload(payload: dict[str, Any]) -> dict[str, Any]:
    clean = dict(payload)
    clean.pop("_id", None)
    return clean


def _safe_create_index(
    collection: Collection, keys: list[tuple[str, Any]] | str, **kwargs: Any
) -> None:
    """Create an index without allowing existing index drift to break requests.

    Indexes are operational infrastructure and should be reconciled by
    scripts/setup_mongodb_indexes.py. Runtime repositories must not make an
    otherwise healthy route fail because an older environment has a compatible
    or conflicting index name.
    """
    try:
        collection.create_index(keys, **kwargs)
    except OperationFailure as exc:
        if exc.code in {85, 86}:  # IndexOptionsConflict / IndexKeySpecsConflict
            return
        raise


class CheckoutIntentRepository:
    COLLECTION = "checkout_intents"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(
            self._collection, [("idempotency_key", 1), ("is_test", 1)], unique=True
        )
        _safe_create_index(
            self._collection, [("business_id", 1), ("status", 1), ("created_at", -1)]
        )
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
        _safe_create_index(
            self._collection, [("provider_subscription_id", 1), ("is_test", 1)]
        )
        _safe_create_index(self._collection, [("expires_at", 1)])

    def find_open_by_key(
        self, idempotency_key: str, *, is_test: bool, now: datetime
    ) -> dict[str, Any] | None:
        return self._collection.find_one(
            {
                "idempotency_key": idempotency_key,
                "is_test": is_test,
                "status": {"$in": ["created", "opened"]},
                "expires_at": {"$gt": now},
            }
        )

    def find_any_by_key(
        self, idempotency_key: str, *, is_test: bool
    ) -> dict[str, Any] | None:
        return self._collection.find_one(
            {"idempotency_key": idempotency_key, "is_test": is_test}
        )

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

    def find_by_provider_order(
        self, provider_order_id: str, *, is_test: bool
    ) -> dict[str, Any] | None:
        return self._collection.find_one(
            {"provider_order_id": provider_order_id, "is_test": is_test}
        )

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
        _safe_create_index(
            self._collection, [("provider_subscription_id", 1), ("is_test", 1)]
        )
        _safe_create_index(self._collection, [("status", 1), ("created_at", -1)])

    def upsert_by_provider_payment(
        self, provider_payment_id: str, fields: dict[str, Any]
    ) -> dict[str, Any]:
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

    def find_by_provider_payment(
        self, provider_payment_id: str, *, is_test: bool
    ) -> dict[str, Any] | None:
        return self._collection.find_one(
            {"provider_payment_id": provider_payment_id, "is_test": is_test}
        )

    def list_by_business(
        self, business_id: str, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        return list(
            self._collection.find({"business_id": business_id})
            .sort("created_at", -1)
            .limit(limit)
        )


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
            return (
                self._collection.find_one({"payment_id": payload["payment_id"]})
                or invoice
            )

    def list_by_business(
        self, business_id: str, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        return list(
            self._collection.find({"business_id": business_id})
            .sort("issued_at", -1)
            .limit(limit)
        )


class WebhookEventRepository:
    COLLECTION = "webhook_event_records"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(
            self._collection, [("provider_event_id", 1), ("is_test", 1)], unique=True
        )
        _safe_create_index(self._collection, [("status", 1), ("received_at", -1)])
        _safe_create_index(self._collection, [("provider_order_id", 1), ("is_test", 1)])
        _safe_create_index(
            self._collection, [("provider_payment_id", 1), ("is_test", 1)]
        )
        _safe_create_index(
            self._collection, [("provider_subscription_id", 1), ("is_test", 1)]
        )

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


class PlanChangeRequestRepository:
    COLLECTION = "plan_change_requests"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(
            self._collection, [("plan_change_request_id", 1)], unique=True
        )
        _safe_create_index(
            self._collection, [("business_id", 1), ("status", 1), ("requested_at", -1)]
        )
        _safe_create_index(
            self._collection, [("business_id", 1), ("request_type", 1), ("status", 1)]
        )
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

    def supersede_pending_downgrades(
        self, business_id: str, *, superseded_by: str | None = None
    ) -> int:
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
                    "note": (
                        f"Superseded by {superseded_by}"
                        if superseded_by
                        else "Superseded by newer request"
                    ),
                }
            },
        )
        return int(result.modified_count)


class EnterpriseInquiryRepository:
    COLLECTION = "enterprise_inquiries"

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[self.COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        _safe_create_index(
            self._collection, [("enterprise_inquiry_id", 1)], unique=True
        )
        _safe_create_index(self._collection, [("business_id", 1), ("created_at", -1)])
        _safe_create_index(self._collection, [("status", 1), ("created_at", -1)])
        _safe_create_index(self._collection, [("work_email", 1), ("created_at", -1)])

    def create(self, inquiry: dict[str, Any]) -> dict[str, Any]:
        payload = _mongo_payload(inquiry)
        self._collection.insert_one(payload)
        return inquiry
