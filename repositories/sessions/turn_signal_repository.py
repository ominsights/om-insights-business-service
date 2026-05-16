"""
Turn signal repository.

Stores raw append-only analytics events emitted by Context Engine after
query completion. This collection is intentionally separate from
operational business/session entities so analytics retention and indexing
can evolve independently.
"""

from datetime import datetime, timezone
from typing import Any, Dict

from pymongo import ASCENDING, DESCENDING
from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import safe_create_index

logger = StructuredLogger.get_logger("business-service")


class TurnSignalRepository:
    """Repository for raw turn-signal event ingestion."""

    def __init__(self, mongodb: MongoDBAdapter, collection_name: str = "turn_signals", ttl_days: int = 90):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[collection_name]
        self._ttl_days = max(1, int(ttl_days or 90))
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        try:
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("timestamp", DESCENDING)],
                name="idx_business_timestamp",
            )
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("session_id", ASCENDING), ("timestamp", DESCENDING)],
                name="idx_business_session_timestamp",
            )
            safe_create_index(
                self._collection,
                [("business_id", ASCENDING), ("query_type", ASCENDING), ("timestamp", DESCENDING)],
                name="idx_business_query_type_timestamp",
            )
            safe_create_index(
                self._collection,
                [("timestamp", ASCENDING)],
                name="idx_turn_signal_ttl",
                expireAfterSeconds=self._ttl_days * 24 * 60 * 60,
            )
            logger.info("Turn signal indexes ensured", ttl_days=self._ttl_days)
        except Exception as e:
            logger.warning(f"Could not create turn signal indexes: {e}")

    def insert(self, doc: Dict[str, Any]) -> None:
        """Insert one append-only turn signal document."""
        payload = dict(doc)
        payload.setdefault("timestamp", datetime.now(timezone.utc))
        self._collection.insert_one(payload)
