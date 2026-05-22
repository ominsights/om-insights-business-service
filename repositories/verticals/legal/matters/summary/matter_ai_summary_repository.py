"""Persistence boundary for Legal matter AI summaries."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from models.verticals.legal import LegalMatterAISummaryRecord


class LegalMatterAISummaryRepository:
    """Stores generated matter summaries as Legal-owned durable state."""

    COLLECTION_NAME = "vertical_legal_matter_ai_summaries"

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
                {
                    "keys": [
                        ("business_id", 1),
                        ("matter_id", 1),
                        ("source_normalized_hash", 1),
                    ],
                    "unique": True,
                },
                {"keys": [("business_id", 1), ("summary_id", 1)], "unique": True},
                {"keys": [("business_id", 1), ("matter_id", 1), ("status", 1)], "unique": False},
                {"keys": [("business_id", 1), ("matter_id", 1), ("updated_at", -1)], "unique": False},
            ],
        )
        self._indexes_ready = True

    def normalized_hash(self, normalized_payload: dict[str, Any]) -> str:
        """Return a stable hash for the normalized provider snapshot payload."""

        payload = json.dumps(normalized_payload or {}, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def create_or_get_pending(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_snapshot_id: str,
        source_normalized_hash: str,
        generated_by: str | None,
    ) -> tuple[dict[str, Any], bool]:
        """Create one pending summary run for a matter/source hash, or return replay."""

        self._ensure_indexes()
        existing = self.find_by_source_hash(
            business_id=business_id,
            matter_id=matter_id,
            source_normalized_hash=source_normalized_hash,
        )
        if existing:
            return existing, False

        previous_doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "status": {"$in": ["completed", "stale"]},
            },
            sort=[("updated_at", -1)],
        )
        previous = self._to_response_doc(previous_doc) if previous_doc else None
        now = _now()
        summary_id = str(uuid4())
        idempotency_key = self.idempotency_key(matter_id, source_normalized_hash)
        doc = {
            "_id": summary_id,
            "summary_id": summary_id,
            "business_id": business_id,
            "matter_id": matter_id,
            "source_snapshot_id": source_snapshot_id,
            "source_normalized_hash": source_normalized_hash,
            "idempotency_key": idempotency_key,
            "status": "pending",
            "summary_sections": {},
            "research_results": {},
            "warnings": [],
            "model_metadata": {},
            "failure_reason": None,
            "generated_by": generated_by,
            "supersedes_summary_id": previous.get("summary_id") if previous else None,
            "queued_at": None,
            "started_at": None,
            "completed_at": None,
            "stale_at": None,
            "created_at": now,
            "updated_at": now,
        }
        try:
            self.collection.insert_one(doc)
        except DuplicateKeyError:
            replay = self.find_by_source_hash(
                business_id=business_id,
                matter_id=matter_id,
                source_normalized_hash=source_normalized_hash,
            )
            if replay:
                return replay, False
            raise
        return self._to_response_doc(doc), True

    def mark_queued(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": "pending"},
            {"$set": {"queued_at": now, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_started(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id, "status": "pending"},
            {"$set": {"started_at": now, "updated_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_completed(
        self,
        *,
        business_id: str,
        summary_id: str,
        summary_sections: dict[str, Any],
        research_results: dict[str, Any],
        warnings: list[dict[str, Any]],
        model_metadata: dict[str, Any],
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id},
            {
                "$set": {
                    "status": "completed",
                    "summary_sections": summary_sections,
                    "research_results": research_results,
                    "warnings": warnings,
                    "model_metadata": model_metadata,
                    "failure_reason": None,
                    "completed_at": now,
                    "updated_at": now,
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_failed(
        self,
        *,
        business_id: str,
        summary_id: str,
        failure_reason: str,
        warnings: list[dict[str, Any]] | None = None,
        model_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        now = _now()
        update: dict[str, Any] = {
            "status": "failed",
            "failure_reason": str(failure_reason or "Matter summary generation failed")[:600],
            "completed_at": now,
            "updated_at": now,
        }
        if warnings is not None:
            update["warnings"] = warnings
        if model_metadata is not None:
            update["model_metadata"] = model_metadata
        doc = self.collection.find_one_and_update(
            {"business_id": business_id, "summary_id": summary_id},
            {"$set": update},
            return_document=ReturnDocument.AFTER,
        )
        return self._to_response_doc(doc) if doc else None

    def mark_stale_for_matter(
        self,
        *,
        business_id: str,
        matter_id: str,
        except_source_hash: str,
    ) -> int:
        """Mark older completed summaries stale when the normalized source changes."""

        self._ensure_indexes()
        now = _now()
        result = self.collection.update_many(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "status": "completed",
                "source_normalized_hash": {"$ne": except_source_hash},
            },
            {"$set": {"status": "stale", "stale_at": now, "updated_at": now}},
        )
        return int(result.modified_count or 0)

    def find_by_id(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one({"business_id": business_id, "summary_id": summary_id})
        return self._to_response_doc(doc) if doc else None

    def find_by_source_hash(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_normalized_hash: str,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        doc = self.collection.find_one(
            {
                "business_id": business_id,
                "matter_id": matter_id,
                "source_normalized_hash": source_normalized_hash,
            }
        )
        return self._to_response_doc(doc) if doc else None

    def find_latest(
        self,
        *,
        business_id: str,
        matter_id: str,
        include_stale: bool = True,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()
        query: dict[str, Any] = {"business_id": business_id, "matter_id": matter_id}
        if not include_stale:
            query["status"] = {"$ne": "stale"}
        doc = self.collection.find_one(query, sort=[("updated_at", -1)])
        return self._to_response_doc(doc) if doc else None

    def idempotency_key(self, matter_id: str, source_normalized_hash: str) -> str:
        return f"matter_ai_summary:{matter_id}:{source_normalized_hash}"

    def _to_response_doc(self, doc: dict[str, Any]) -> dict[str, Any]:
        response = dict(doc)
        response.pop("_id", None)
        return LegalMatterAISummaryRecord.model_validate(response).model_dump(mode="json")


def _now() -> datetime:
    return datetime.now(timezone.utc)
