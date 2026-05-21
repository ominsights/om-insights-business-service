"""Mongo repository for observe-only learning observations."""

from datetime import datetime, timezone
from typing import Any, Dict, Iterable

from pymongo import ASCENDING, DESCENDING
from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import safe_create_index

logger = StructuredLogger.get_logger("business-service")

_COLLECTION_NAME = "learning_observations"


class LearningObservationRepository:
    """Stores observed CE learning candidates without promoting them to KB."""

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[_COLLECTION_NAME]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create indexes for dedupe and review queries."""
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        try:
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("candidate_hash", ASCENDING)],
                name="idx_learning_observation_dedupe",
                unique=True,
            )
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("status", ASCENDING), ("last_seen_at", DESCENDING)],
                name="idx_learning_observation_review",
            )
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("user_id", ASCENDING), ("last_seen_at", DESCENDING)],
                name="idx_learning_observation_user",
            )
        except Exception as exc:
            logger.warning(f"Could not create learning-observation indexes: {exc}")

    def upsert_many(self, documents: Iterable[Dict[str, Any]]) -> Dict[str, int]:
        """Idempotently store observations and increment duplicate sightings."""
        stored = 0
        duplicates = 0
        for document in documents:
            now = document.get("last_seen_at") or datetime.now(timezone.utc)
            candidate_hash = document["candidate_hash"]
            set_on_insert = dict(document)
            set_on_insert.setdefault("created_at", now)
            set_on_insert.setdefault("seen_count", 0)
            result = self._collection.update_one(
                {
                    "business_id": document["business_id"],
                    "candidate_hash": candidate_hash,
                },
                {
                    "$setOnInsert": set_on_insert,
                    "$set": {"last_seen_at": now},
                    "$inc": {"seen_count": 1},
                },
                upsert=True,
            )
            if getattr(result, "upserted_id", None):
                stored += 1
            else:
                duplicates += 1
        return {"stored_count": stored, "duplicate_count": duplicates}
