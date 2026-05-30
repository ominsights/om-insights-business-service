"""
Chat Session Repository.

Data access layer for the chat_sessions collection.
All queries scoped by (business_id, user_id) for tenant isolation.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo import ReturnDocument
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import safe_create_index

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
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        try:
            col = self._mongodb.db[self._collection_name]
            safe_create_index(
                col,
                [("business_id", 1), ("user_id", 1), ("updated_at", -1)],
                name="idx_chat_sessions_owner_updated",
                background=True,
            )
            safe_create_index(
                col,
                [("business_id", 1), ("user_id", 1), ("session_id", 1)],
                name="idx_chat_sessions_owner_session",
                unique=True,
                partialFilterExpression={
                    "business_id": {"$exists": True},
                    "user_id": {"$exists": True},
                    "session_id": {"$exists": True},
                },
                background=True,
            )
            safe_create_index(
                col,
                [("business_id", 1), ("user_id", 1), ("document_id", 1), ("updated_at", -1)],
                name="idx_chat_sessions_owner_document_updated",
                background=True,
            )
            safe_create_index(
                col,
                [("business_id", 1), ("user_id", 1), ("initial_client_session_id", 1)],
                name="idx_chat_sessions_owner_initial_client_session",
                unique=True,
                partialFilterExpression={
                    "business_id": {"$exists": True},
                    "user_id": {"$exists": True},
                    "initial_client_session_id": {"$exists": True},
                },
                background=True,
            )
            safe_create_index(
                col,
                [("business_id", 1), ("user_id", 1), ("session_scope.mode", 1), ("updated_at", -1)],
                name="idx_chat_sessions_owner_scope_updated",
                background=True,
            )
            safe_create_index(
                col,
                [("message_count", 1), ("created_at", 1)],
                name="idx_chat_sessions_cleanup_eligibility",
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
            query_filter["surface"] = "document_chat"
        else:
            query_filter["document_id"] = None
            query_filter["surface"] = {"$ne": "document_chat"}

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
                    "session_scope": 1,
                    "active_context": 1,
                    "scope_revision": 1,
                    "surface": 1,
                    "message_count": {"$ifNull": ["$message_count", 0]},
                    "last_message_preview": 1,
                }
            },
        ]

        items = []
        for doc in col.aggregate(pipeline):
            items.append(
                {
                    "session_id": doc.get("session_id"),
                    "title": doc.get("title", "New Chat"),
                    "message_count": doc.get("message_count", 0),
                    "last_message_preview": doc.get("last_message_preview"),
                    "created_at": doc.get("created_at", datetime.now(timezone.utc)),
                    "updated_at": doc.get("updated_at", datetime.now(timezone.utc)),
                    "document_id": doc.get("document_id"),
                    "active_context": doc.get("active_context") or doc.get("session_scope"),
                    "scope_revision": int(
                        doc.get("scope_revision") or (doc.get("session_scope") or {}).get("revision") or 0
                    ),
                    "surface": doc.get("surface") or "ask_ai",
                }
            )

        return items, total

    def get_by_id(self, session_id: str, business_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        """Return full session document including messages, or None."""
        col = self._mongodb.db[self._collection_name]
        return col.find_one({"session_id": session_id, "business_id": business_id, "user_id": user_id})

    def get_by_client_session_id(
        self,
        client_session_id: str,
        business_id: str,
        user_id: str,
    ) -> Optional[Dict[str, Any]]:
        """Return one session created for a browser-local temp id."""
        col = self._mongodb.db[self._collection_name]
        return col.find_one(
            {
                "business_id": business_id,
                "user_id": user_id,
                "initial_client_session_id": client_session_id,
            }
        )

    def create(self, doc: Dict[str, Any]) -> None:
        """Insert a new session document."""
        col = self._mongodb.db[self._collection_name]
        col.insert_one(doc)

    def update_session_scope(
        self,
        *,
        session_id: str,
        business_id: str,
        user_id: str,
        session_scope: Dict[str, Any],
        updated_at: datetime,
    ) -> bool:
        """Persist the Business Service-owned active Ask AI context."""
        col = self._mongodb.db[self._collection_name]
        result = col.update_one(
            {"session_id": session_id, "business_id": business_id, "user_id": user_id},
            {
                "$set": {
                    "session_scope": session_scope,
                    "active_context": session_scope,
                    "scope_revision": int(session_scope.get("revision") or 0),
                    "updated_at": updated_at,
                }
            },
            upsert=False,
        )
        return bool(getattr(result, "matched_count", 0))

    def acquire_query_lock(
        self,
        *,
        session_id: str,
        business_id: str,
        user_id: str,
        lock_id: str,
        acquired_at: datetime,
        expires_at: datetime,
    ) -> bool:
        """Claim the active query lock for a session if it is free or expired."""
        col = self._mongodb.db[self._collection_name]
        result = col.find_one_and_update(
            {
                "session_id": session_id,
                "business_id": business_id,
                "user_id": user_id,
                "$or": [
                    {"query_lock": {"$exists": False}},
                    {"query_lock": None},
                    {"query_lock.expires_at": {"$lte": acquired_at}},
                ],
            },
            {
                "$set": {
                    "query_lock": {
                        "lock_id": lock_id,
                        "acquired_at": acquired_at,
                        "expires_at": expires_at,
                    }
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return result is not None

    def release_query_lock(
        self,
        *,
        session_id: str,
        business_id: str,
        user_id: str,
        lock_id: str,
    ) -> bool:
        """Release a query lock only if the caller still owns it."""
        col = self._mongodb.db[self._collection_name]
        result = col.update_one(
            {
                "session_id": session_id,
                "business_id": business_id,
                "user_id": user_id,
                "query_lock.lock_id": lock_id,
            },
            {"$unset": {"query_lock": ""}},
            upsert=False,
        )
        return bool(getattr(result, "matched_count", 0))

    def update_title(
        self,
        session_id: str,
        business_id: str,
        user_id: str,
        title: str,
        updated_at: datetime,
    ) -> Optional[Dict[str, Any]]:
        """Rename a session without replacing its messages."""
        col = self._mongodb.db[self._collection_name]
        query = {"session_id": session_id, "business_id": business_id, "user_id": user_id}
        return col.find_one_and_update(
            query,
            {"$set": {"title": title, "updated_at": updated_at}},
            return_document=ReturnDocument.AFTER,
        )

    def append_messages_once(
        self,
        *,
        session_id: str,
        business_id: str,
        user_id: str,
        messages: List[Dict[str, Any]],
        dedupe_key: str,
        title_on_insert: str,
        created_at: datetime,
        updated_at: datetime,
        last_message_preview: Optional[str],
        document_id: Optional[str] = None,
        session_scope: Optional[Dict[str, Any]] = None,
        surface: str = "ask_ai",
    ) -> bool:
        """Append a query turn without duplicating the same idempotent request."""
        if not messages:
            return False

        col = self._mongodb.db[self._collection_name]
        existing_messages_expr = {"$ifNull": ["$messages", []]}
        duplicate_expr = {"$in": [dedupe_key, {"$ifNull": ["$messages.dedupe_key", []]}]}
        base_count_expr = {"$size": existing_messages_expr}

        set_stage: Dict[str, Any] = {
            "session_id": {"$ifNull": ["$session_id", session_id]},
            "business_id": {"$ifNull": ["$business_id", business_id]},
            "user_id": {"$ifNull": ["$user_id", user_id]},
            "title": {
                "$cond": [
                    {
                        "$and": [
                            {"$eq": ["$_query_turn_already_recorded", False]},
                            {"$eq": [base_count_expr, 0]},
                            {
                                "$or": [
                                    {"$eq": [{"$ifNull": ["$title", ""]}, ""]},
                                    {"$eq": ["$title", "New Chat"]},
                                ]
                            },
                        ]
                    },
                    title_on_insert,
                    {"$ifNull": ["$title", title_on_insert]},
                ]
            },
            "created_at": {"$ifNull": ["$created_at", created_at]},
            "messages": {
                "$cond": [
                    "$_query_turn_already_recorded",
                    existing_messages_expr,
                    {"$concatArrays": [existing_messages_expr, messages]},
                ]
            },
            "message_count": {
                "$cond": [
                    "$_query_turn_already_recorded",
                    base_count_expr,
                    {"$add": [base_count_expr, len(messages)]},
                ]
            },
            "last_message_preview": {
                "$cond": [
                    "$_query_turn_already_recorded",
                    {"$ifNull": ["$last_message_preview", last_message_preview]},
                    last_message_preview,
                ]
            },
            "updated_at": {
                "$cond": [
                    "$_query_turn_already_recorded",
                    {"$ifNull": ["$updated_at", updated_at]},
                    updated_at,
                ]
            },
            "surface": "document_chat" if document_id and surface == "document_chat" else "ask_ai",
            "document_id": document_id if document_id and surface == "document_chat" else None,
        }
        if session_scope:
            set_stage["session_scope"] = session_scope
            set_stage["active_context"] = session_scope
            set_stage["scope_revision"] = int(session_scope.get("revision") or 0)

        query = {"session_id": session_id, "business_id": business_id, "user_id": user_id}
        update_pipeline = [
            {"$set": {"_query_turn_already_recorded": duplicate_expr}},
            {"$set": set_stage},
            {"$unset": "_query_turn_already_recorded"},
        ]
        result = col.update_one(query, update_pipeline, upsert=False)
        return bool(getattr(result, "matched_count", 0))

    def delete(self, session_id: str, business_id: str, user_id: str) -> bool:
        """Delete a session. Returns True if a document was removed."""
        col = self._mongodb.db[self._collection_name]
        result = col.delete_one({"session_id": session_id, "business_id": business_id, "user_id": user_id})
        return result.deleted_count > 0

    def find_empty_sessions_for_cleanup(
        self,
        *,
        cutoff: datetime,
        max_delete: int,
        business_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Return bounded empty sessions eligible for cleanup.

        Uses stored message_count so the cleanup index can be used. New writes
        maintain message_count; legacy docs without the field are left alone
        until touched/backfilled instead of forcing a collection scan.
        """
        if max_delete <= 0:
            return []
        col = self._mongodb.db[self._collection_name]
        query: Dict[str, Any] = {
            "message_count": 0,
            "created_at": {"$lt": cutoff},
        }
        if business_id:
            query["business_id"] = business_id
        cursor = (
            col.find(
                query,
                {"_id": 1, "business_id": 1, "user_id": 1, "session_id": 1},
            )
            .sort("created_at", 1)
            .limit(max_delete)
        )
        return list(cursor)

    def delete_sessions_by_ids(self, object_ids: List[Any]) -> int:
        """Delete sessions by Mongo _id. Returns deleted count."""
        if not object_ids:
            return 0
        col = self._mongodb.db[self._collection_name]
        result = col.delete_many({"_id": {"$in": object_ids}})
        return int(result.deleted_count or 0)
