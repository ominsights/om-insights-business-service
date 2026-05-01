"""
Chat Session Repository.

Data access layer for the chat_sessions collection.
All queries scoped by (business_id, user_id) for tenant isolation.
"""

import re
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class ChatSessionRepository:
    """
    Repository for chat session CRUD operations.

    Collection: chat_sessions (business-service database).
    All queries scoped by (business_id, user_id).
    """

    COLLECTION_NAME = "chat_sessions"

    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        self._mongodb = mongodb
        self._collection_name = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create compound indexes for fast tenant-scoped queries."""
        try:
            col = self._mongodb.db[self._collection_name]
            col.create_index(
                [("business_id", 1), ("user_id", 1), ("updated_at", -1)],
                name="idx_chat_sessions_owner_updated",
                background=True,
            )
            col.create_index(
                [("business_id", 1), ("user_id", 1), ("session_id", 1)],
                name="idx_chat_sessions_owner_session",
                background=True,
            )
            col.create_index(
                [("business_id", 1), ("user_id", 1), ("document_id", 1), ("updated_at", -1)],
                name="idx_chat_sessions_owner_document_updated",
                background=True,
            )
        except Exception as exc:
            logger.warning("Failed to ensure chat_sessions indexes", error=str(exc))

    # ── Queries ───────────────────────────────────────────────────────

    def list_lightweight(
        self,
        business_id: str,
        user_id: str,
        *,
        document_id: Optional[str] = None,
        limit: int = 20,
        skip: int = 0,
    ) -> tuple[List[Dict[str, Any]], int]:
        """
        Return lightweight session metadata (no messages) for the sidebar.

        Uses an aggregation pipeline with $project to avoid loading message
        arrays. Returns (items, total_count).
        """
        col = self._mongodb.db[self._collection_name]

        query_filter: Dict[str, Any] = {"business_id": business_id, "user_id": user_id}
        if document_id:
            query_filter["document_id"] = document_id
        else:
            query_filter["session_id"] = {"$not": {"$regex": "^doc_chat_"}}

        total = col.count_documents(query_filter)

        pipeline = [
            {"$match": query_filter},
            {"$sort": {"updated_at": -1}},
            {"$skip": skip},
            {"$limit": limit},
            {
                "$project": {
                    "_id": 0,
                    "session_id": 1,
                    "title": 1,
                    "created_at": 1,
                    "updated_at": 1,
                    "document_id": 1,
                    "message_count": {"$size": {"$ifNull": ["$messages", []]}},
                    "last_message": {"$arrayElemAt": [{"$ifNull": ["$messages", []]}, -1]},
                }
            },
        ]

        items = []
        for doc in col.aggregate(pipeline):
            last_msg = doc.get("last_message") or {}
            preview = None
            if last_msg:
                content = last_msg.get("content", "")
                preview = (content[:100] + "...") if len(content) > 100 else content

            items.append({
                "session_id": doc.get("session_id"),
                "title": doc.get("title", "New Chat"),
                "message_count": doc.get("message_count", 0),
                "last_message_preview": preview,
                "created_at": doc.get("created_at", datetime.now(timezone.utc)),
                "updated_at": doc.get("updated_at", datetime.now(timezone.utc)),
                "document_id": doc.get("document_id"),
            })

        return items, total

    def get_by_id(
        self, session_id: str, business_id: str, user_id: str
    ) -> Optional[Dict[str, Any]]:
        """Return full session document including messages, or None."""
        col = self._mongodb.db[self._collection_name]
        return col.find_one(
            {"session_id": session_id, "business_id": business_id, "user_id": user_id}
        )

    def create(self, doc: Dict[str, Any]) -> None:
        """Insert a new session document."""
        col = self._mongodb.db[self._collection_name]
        col.insert_one(doc)

    def upsert(
        self,
        session_id: str,
        business_id: str,
        user_id: str,
        set_fields: Dict[str, Any],
        set_on_insert: Dict[str, Any],
    ) -> None:
        """Upsert a session — create if missing, update if exists."""
        col = self._mongodb.db[self._collection_name]
        col.update_one(
            {"session_id": session_id, "business_id": business_id, "user_id": user_id},
            {"$set": set_fields, "$setOnInsert": set_on_insert},
            upsert=True,
        )

    def delete(self, session_id: str, business_id: str, user_id: str) -> bool:
        """Delete a session. Returns True if a document was removed."""
        col = self._mongodb.db[self._collection_name]
        result = col.delete_one(
            {"session_id": session_id, "business_id": business_id, "user_id": user_id}
        )
        return result.deleted_count > 0

    def find_existing_ids(
        self, session_ids: List[str], business_id: str, user_id: str
    ) -> set[str]:
        """Return the subset of session_ids that already exist in the collection."""
        if not session_ids:
            return set()
        col = self._mongodb.db[self._collection_name]
        cursor = col.find(
            {
                "session_id": {"$in": session_ids},
                "business_id": business_id,
                "user_id": user_id,
            },
            {"session_id": 1},
        )
        return {doc["session_id"] for doc in cursor}

    def insert_many(self, docs: List[Dict[str, Any]]) -> int:
        """Batch-insert session documents. Returns inserted count."""
        if not docs:
            return 0
        col = self._mongodb.db[self._collection_name]
        result = col.insert_many(docs)
        return len(result.inserted_ids)
