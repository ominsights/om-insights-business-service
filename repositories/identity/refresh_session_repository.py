"""Identity repository shared imports."""

from datetime import datetime, timezone
from typing import Optional

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from models.identity.entities import RefreshSession

logger = StructuredLogger.get_logger("business-service")


class SessionRepository:
    """
    Repository for session/refresh token management.

    Uses shared_layer MongoDBAdapter for consistent database access.
    """

    COLLECTION_NAME = "sessions"

    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        """Initialize with MongoDB adapter."""
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create necessary indexes for sessions collection."""
        # Only create non-TTL indexes here - TTL indexes are created by seed script
        indexes = [
            {"keys": [("session_id", 1)], "unique": True},
            {"keys": [("user_id", 1)], "unique": False},
            {"keys": [("refresh_token_hash", 1)], "unique": False},
            # Skip expires_at - TTL index already exists from seed script
        ]
        try:
            self._mongodb.ensure_collection_exists(self._collection, indexes)
        except Exception as e:
            # Ignore index conflicts - indexes may already exist with different options
            logger.warning("Index creation warning", collection=self._collection, error=str(e))

    def create(self, session: RefreshSession) -> RefreshSession:
        """Create a new session."""
        doc = session.to_mongo_dict()
        result = self._mongodb.insert_one(self._collection, doc)

        if result:
            logger.info(
                "Created session",
                session_id=session.session_id,
                user_id=session.user_id,
            )
        return session

    def get_by_id(self, session_id: str) -> Optional[RefreshSession]:
        """Get session by ID."""
        doc = self._mongodb.find_one(self._collection, {"_id": session_id})
        if doc:
            return RefreshSession.from_mongo_dict(doc)
        return None

    def get_by_token_hash(self, token_hash: str) -> Optional[RefreshSession]:
        """Get session by refresh token hash."""
        doc = self._mongodb.find_one(
            self._collection,
            {
                "refresh_token_hash": token_hash,
                "is_valid": True,
                "expires_at": {"$gt": datetime.now(timezone.utc)},
            },
        )
        if doc:
            return RefreshSession.from_mongo_dict(doc)
        return None

    def invalidate(self, session_id: str) -> bool:
        """Invalidate a session."""
        success = self._mongodb.update_one(self._collection, {"_id": session_id}, {"is_valid": False}, upsert=False)
        if success:
            logger.info("Invalidated session", session_id=session_id)
        return success

    def invalidate_all_for_user(self, user_id: str) -> int:
        """
        Invalidate all sessions for a user.

        Returns count of invalidated sessions.
        """
        # Get all sessions for user
        sessions = self._mongodb.find_many(self._collection, {"user_id": user_id, "is_valid": True}, limit=1000)

        count = 0
        for session in sessions:
            session_id = session.get("_id") or session.get("session_id")
            if session_id:
                self._mongodb.update_one(
                    self._collection,
                    {"_id": session_id},
                    {"is_valid": False},
                    upsert=False,
                )
                count += 1

        if count > 0:
            logger.info(
                "Invalidated all sessions for user",
                user_id=user_id,
                count=count,
            )
        return count

    def update_last_used(self, session_id: str) -> None:
        """Update last used timestamp."""
        self._mongodb.update_one(
            self._collection,
            {"_id": session_id},
            {"last_used_at": datetime.now(timezone.utc)},
            upsert=False,
        )

    def cleanup_expired(self) -> int:
        """
        Remove expired sessions.

        Returns count of removed sessions.
        """
        # Find expired sessions
        expired = self._mongodb.find_many(
            self._collection,
            {"expires_at": {"$lt": datetime.now(timezone.utc)}},
            limit=10000,
        )

        count = 0
        for session in expired:
            session_id = session.get("_id") or session.get("session_id")
            if session_id:
                self._mongodb.delete_one(self._collection, {"_id": session_id})
                count += 1

        if count > 0:
            logger.info("Cleaned up expired sessions", count=count)
        return count
