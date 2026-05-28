"""MongoDB repository for legal matters."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter


class LegalCourtImportRepository:
    """Persistence boundary for raw provider import snapshots."""

    COLLECTION_NAME = "vertical_legal_court_imports"
    RETENTION_DAYS = 90

    def __init__(self, mongodb: MongoDBAdapter):
        self.mongodb = mongodb
        self._indexes_ready = False
        self._ensure_indexes()

    @property
    def collection(self):
        return self.mongodb.db[self.COLLECTION_NAME]

    def _ensure_indexes(self) -> None:
        if self._indexes_ready:
            return
        if not getattr(self.mongodb, "auto_create_indexes", True):
            self._indexes_ready = True
            return
        self.mongodb.ensure_collection_exists(
            self.COLLECTION_NAME,
            [
                {"keys": [("snapshot_id", 1)], "unique": True},
                {"keys": [("business_id", 1), ("created_at", -1)], "unique": False},
                {"keys": [("business_id", 1), ("matter_id", 1)], "unique": False},
            ],
        )
        self._ensure_retention_metadata_index()
        self._indexes_ready = True

    def _ensure_retention_metadata_index(self) -> None:
        for index in self.collection.list_indexes():
            if list(index.get("key", {}).items()) == [("expires_at", 1)] and index.get("expireAfterSeconds") != 0:
                self.collection.drop_index(index["name"])
        self.collection.create_index([("expires_at", 1)], name="expires_at_1", expireAfterSeconds=0)

    def create_snapshot(
        self,
        *,
        business_id: str,
        provider: str,
        request_kind: str,
        provider_request_id: str | None,
        request_hash: str | None,
        raw_payload: dict[str, Any] | list[Any] | None,
        normalized_payload: dict[str, Any],
        warnings: list[dict[str, Any]],
        status: str = "previewed",
        provider_transport: dict[str, Any] | None = None,
        quality: dict[str, Any] | None = None,
        source_index: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        snapshot_id = str(uuid4())
        expires_at = now + timedelta(days=self.RETENTION_DAYS)
        source_index = self._with_source_index_snapshot_metadata(
            source_index or {},
            snapshot_id=snapshot_id,
            retained_until=expires_at,
            raw_payload_retained=raw_payload is not None,
        )
        doc = {
            "_id": snapshot_id,
            "snapshot_id": snapshot_id,
            "business_id": business_id,
            "matter_id": None,
            "provider": provider,
            "provider_request_id": provider_request_id,
            "request_kind": request_kind,
            "request_hash": request_hash,
            "raw_payload": raw_payload,
            "normalized_payload": normalized_payload,
            "provider_transport": provider_transport or {},
            "quality": quality or {},
            "source_index": source_index,
            "warnings": warnings,
            "status": status,
            "redacted": True,
            "stored": True,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
            "expires_at": expires_at,
        }
        self.collection.insert_one(doc)
        return self._to_public_doc(doc)

    def find_by_id(
        self,
        business_id: str,
        snapshot_id: str,
        *,
        include_expired: bool = False,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        query: dict[str, Any] = {
            "business_id": business_id,
            "snapshot_id": snapshot_id,
            "is_active": True,
        }
        if not include_expired:
            query["expires_at"] = {"$gt": datetime.now(timezone.utc)}

        doc = self.collection.find_one(query)
        if not doc:
            return None
        if include_expired and self._is_expired(doc) and doc.get("raw_payload") is not None:
            self.collection.update_one(
                {
                    "business_id": business_id,
                    "snapshot_id": snapshot_id,
                    "is_active": True,
                },
                {
                    "$set": {
                        "raw_payload": None,
                        "updated_at": datetime.now(timezone.utc),
                    }
                },
            )
            doc["raw_payload"] = None
        return self._to_public_doc(doc)

    def mark_confirmed(self, business_id: str, snapshot_id: str, matter_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()

        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "snapshot_id": snapshot_id,
                "is_active": True,
                "expires_at": {"$gt": datetime.now(timezone.utc)},
            },
            {
                "$set": {
                    "matter_id": matter_id,
                    "status": "confirmed",
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_public_doc(result)

    def soft_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.update_many(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {
                "$set": {
                    "is_active": False,
                    "status": "deleted",
                    "updated_at": now,
                    "deleted_at": now,
                }
            },
        )
        return result.modified_count

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Hard-delete all import snapshots for a matter."""
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return result.deleted_count

    def _to_public_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        return response

    def _with_source_index_snapshot_metadata(
        self,
        source_index: dict[str, Any],
        *,
        snapshot_id: str,
        retained_until: datetime,
        raw_payload_retained: bool,
    ) -> dict[str, Any]:
        if not isinstance(source_index, dict):
            return {}
        retained_until_value = retained_until.isoformat()
        next_index: dict[str, Any] = {}
        for source_ref, entry in source_index.items():
            if not isinstance(entry, dict):
                continue
            next_index[str(source_ref)] = {
                **entry,
                "snapshot_id": snapshot_id,
                "retained_until": retained_until_value,
                "raw_payload_retained": raw_payload_retained,
            }
        return next_index

    def _is_expired(self, doc: dict[str, Any]) -> bool:
        expires_at = doc.get("expires_at")
        if not isinstance(expires_at, datetime):
            return False
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= datetime.now(timezone.utc)
