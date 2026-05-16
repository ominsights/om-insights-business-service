"""MongoDB repository for legal matters."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import (
    LegalChangeSignalResponse,
)
from services.verticals.legal.policies.change_signal_policy import (
    BASELINE_PROVIDER_OBSERVATION_SIGNAL_KINDS,
    is_non_material_change_signal,
)


class LegalChangeSignalRepository:
    """Persistence boundary for imported matter change signals."""

    COLLECTION_NAME = "vertical_legal_change_signals"

    def __init__(self, mongodb: MongoDBAdapter):
        self.mongodb = mongodb
        self._indexes_ready = False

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
                {"keys": [("change_id", 1)], "unique": True},
                {
                    "keys": [("business_id", 1), ("matter_id", 1), ("detected_at", -1)],
                    "unique": False,
                },
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("is_new_since_last_review", 1),
                    ],
                    "unique": False,
                },
            ],
        )
        self._indexes_ready = True

    def create_many(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str | None,
        changes: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        self._ensure_indexes()
        if not changes:
            return []

        now = datetime.now(timezone.utc)
        docs = []
        for change in changes:
            change_id = str(uuid4())
            docs.append(
                {
                    "_id": change_id,
                    "change_id": change_id,
                    "business_id": business_id,
                    "matter_id": matter_id,
                    **change,
                    "source_snapshot_id": snapshot_id,
                    "is_active": True,
                    "created_at": now,
                    "updated_at": now,
                }
            )
        self.collection.insert_many(docs)
        return [self._to_response_doc(doc) for doc in docs]

    def list_by_matter(self, *, business_id: str, matter_id: str) -> list[dict[str, Any]]:
        self._ensure_indexes()
        cursor = (
            self.collection.find(
                {
                    "business_id": business_id,
                    "matter_id": matter_id,
                    "is_active": True,
                    "change_kind": {"$nin": list(BASELINE_PROVIDER_OBSERVATION_SIGNAL_KINDS)},
                }
            )
            .sort("detected_at", -1)
            .limit(200)
        )
        return [self._to_response_doc(doc) for doc in cursor if not is_non_material_change_signal(doc)]

    def soft_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.update_many(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {"$set": {"is_active": False, "updated_at": now, "deleted_at": now}},
        )
        return result.modified_count

    def hard_delete_by_matter(self, business_id: str, matter_id: str) -> int:
        """Hard-delete all change signal records for a matter."""
        result = self.collection.delete_many({"business_id": business_id, "matter_id": matter_id})
        return result.deleted_count

    def review_signal(
        self,
        *,
        business_id: str,
        matter_id: str,
        change_id: str,
        reviewed: bool,
        reviewed_by: str,
        review_note: str | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        updates: dict[str, Any] = {
            "is_new_since_last_review": not reviewed,
            "updated_at": now,
        }
        if reviewed:
            updates.update(
                {
                    "reviewed_at": now,
                    "reviewed_by": reviewed_by,
                    "review_note": review_note,
                }
            )
        else:
            updates.update(
                {
                    "reviewed_at": None,
                    "reviewed_by": None,
                    "review_note": review_note,
                }
            )

        result = self.collection.find_one_and_update(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "change_id": change_id,
                "is_active": True,
            },
            {"$set": updates},
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def unreviewed_counts_by_matter(
        self,
        *,
        business_id: str,
        matter_ids: list[str],
    ) -> dict[str, dict[str, Any]]:
        self._ensure_indexes()
        if not matter_ids:
            return {}

        cursor = self.collection.find(
            {
                "business_id": business_id,
                "matter_id": {"$in": matter_ids},
                "is_active": True,
                "is_new_since_last_review": True,
                "change_kind": {"$nin": list(BASELINE_PROVIDER_OBSERVATION_SIGNAL_KINDS)},
            }
        )
        counts: dict[str, dict[str, Any]] = {}
        for doc in cursor:
            if is_non_material_change_signal(doc):
                continue
            matter_id = doc["matter_id"]
            summary = counts.setdefault(
                matter_id,
                {
                    "unreviewed_change_signal_count": 0,
                    "latest_change_signal_at": doc.get("detected_at"),
                },
            )
            summary["unreviewed_change_signal_count"] += 1
            detected_at = doc.get("detected_at")
            if detected_at and (
                summary.get("latest_change_signal_at") is None or detected_at > summary["latest_change_signal_at"]
            ):
                summary["latest_change_signal_at"] = detected_at
        return counts

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        return LegalChangeSignalResponse.model_validate(response).model_dump(mode="json")
