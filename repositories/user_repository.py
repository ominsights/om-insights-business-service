"""
User Repository.

Data access layer for user entities in MongoDB.
Uses shared_layer MongoDBAdapter for database operations.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from models.identity.entities import OTPCode, Session, User, UserStatus

logger = StructuredLogger.get_logger("business-service")


class UserRepository:
    """
    Repository for User entity CRUD operations.

    All database operations for users go through this class.
    Uses shared_layer MongoDBAdapter for consistent database access.
    """

    COLLECTION_NAME = "users"

    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        """Initialize with MongoDB adapter."""
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create necessary indexes for users collection."""
        indexes = [
            {"keys": [("user_id", 1)], "unique": True},
            {"keys": [("email", 1)], "unique": True},
            {"keys": [("phone", 1)], "unique": True},
            {"keys": [("business_id", 1)], "unique": False},
            {"keys": [("status", 1)], "unique": False},
        ]
        self._mongodb.ensure_collection_exists(self._collection, indexes)

    def create(self, user: User) -> User:
        """
        Create a new user.

        Args:
                user: User entity to create

        Returns:
                Created user

        Raises:
                ValueError: If user_id, email, or phone already exists
        """
        doc = user.to_mongo_dict()
        result = self._mongodb.insert_one(self._collection, doc)

        if not result:
            # Check for duplicates
            existing_email = self._mongodb.find_one(
                self._collection, {"email": user.email}
            )
            if existing_email:
                raise ValueError(f"Email already exists: {user.email}")

            existing_phone = self._mongodb.find_one(
                self._collection, {"phone": user.phone}
            )
            if existing_phone:
                raise ValueError(f"Phone already exists: {user.phone}")

            raise ValueError("Failed to create user")

        logger.info(
            "Created user",
            user_id=user.user_id,
            email=user.email,
        )
        return user

    def get_by_id(self, user_id: str) -> Optional[User]:
        """Get user by ID."""
        doc = self._mongodb.find_one(self._collection, {"_id": user_id})
        if doc:
            return User.from_mongo_dict(doc)
        return None

    def get_by_email(self, email: str) -> Optional[User]:
        """Get user by email."""
        doc = self._mongodb.find_one(self._collection, {"email": email.lower()})
        if doc:
            return User.from_mongo_dict(doc)
        return None

    def get_by_phone(self, phone: str) -> Optional[User]:
        """Get user by phone number."""
        doc = self._mongodb.find_one(self._collection, {"phone": phone})
        if doc:
            return User.from_mongo_dict(doc)
        return None

    def update(self, user_id: str, updates: Dict[str, Any]) -> Optional[User]:
        """
        Update user fields.

        Args:
                user_id: User to update
                updates: Dictionary of fields to update

        Returns:
                Updated user if found, None otherwise
        """
        updates["updated_at"] = datetime.now(timezone.utc)

        success = self._mongodb.update_one(
            self._collection, {"_id": user_id}, updates, upsert=False
        )

        if success:
            logger.info("Updated user", user_id=user_id)
            return self.get_by_id(user_id)
        return None

    def update_last_login(self, user_id: str) -> None:
        """Update last login timestamp."""
        self._mongodb.update_one(
            self._collection,
            {"_id": user_id},
            {"last_login": datetime.now(timezone.utc)},
            upsert=False,
        )

    def verify_user(self, user_id: str) -> Optional[User]:
        """Mark user as verified."""
        return self.update(
            user_id, {"is_verified": True, "status": UserStatus.VERIFIED.value}
        )

    def soft_delete(self, user_id: str) -> bool:
        """
        Soft delete and anonymize a user account.

        The original email/phone are released from unique indexes so the user
        can register again later with the same contact details.
        """
        existing = self.get_by_id(user_id)
        if not existing or not existing.is_active:
            return False

        now = datetime.now(timezone.utc)
        success = self._mongodb.update_one(
            self._collection,
            {"_id": user_id},
            {
                "email": f"deleted+{user_id}@deleted.ominsights.local",
                "phone": f"deleted:{user_id}",
                "name": "Deleted User",
                "avatar_url": None,
                "business_id": None,
                "status": UserStatus.SUSPENDED.value,
                "is_active": False,
                "deleted_at": now,
                "updated_at": now,
            },
            upsert=False,
        )
        if success:
            logger.info("Soft deleted user", user_id=user_id)
        return success

    def delete(self, user_id: str) -> bool:
        """
        Delete a user (used for rollback on failed registration).

        Args:
                user_id: User to delete

        Returns:
                True if deleted, False otherwise
        """
        success = self._mongodb.delete_one(self._collection, {"_id": user_id})
        if success:
            logger.info("Deleted user", user_id=user_id)
        return success

    def suspend_user(self, user_id: str) -> Optional[User]:
        """Suspend user account."""
        return self.update(user_id, {"status": UserStatus.SUSPENDED.value})

    def link_business(self, user_id: str, business_id: str) -> Optional[User]:
        """Link a business to user."""
        return self.update(user_id, {"business_id": business_id})

    def unlink_business(self, business_id: str) -> int:
        """Unlink every user still pointing at a soft-deleted business."""
        now = datetime.now(timezone.utc)
        collection = self._mongodb.get_collection(self._collection)
        result = collection.update_many(
            {"business_id": business_id},
            {"$set": {"business_id": None, "updated_at": now}},
        )
        unlinked_count = int(result.modified_count or 0)
        if unlinked_count:
            logger.info(
                "Unlinked users from business",
                business_id=business_id,
                count=unlinked_count,
            )
        return unlinked_count

    def list_users(
        self,
        role: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Tuple[List[Dict], int]:
        """List users with filters and pagination using native MongoDB operations."""
        query = {}

        if role:
            query["role"] = role
        if status:
            query["status"] = status
        if search:
            import re

            escaped = re.escape(search)
            query["$or"] = [
                {"name": {"$regex": escaped, "$options": "i"}},
                {"email": {"$regex": escaped, "$options": "i"}},
            ]

        collection = self._mongodb.get_collection(self._collection)

        total = collection.count_documents(query)

        skip = (page - 1) * page_size
        cursor = (
            collection.find(query).sort("created_at", -1).skip(skip).limit(page_size)
        )
        paginated_docs = list(cursor)

        logger.info("Listed users", total=total, page=page, page_size=page_size)

        return paginated_docs, total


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
            logger.warning(
                "Index creation warning", collection=self._collection, error=str(e)
            )

    def create(self, session: Session) -> Session:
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

    def get_by_id(self, session_id: str) -> Optional[Session]:
        """Get session by ID."""
        doc = self._mongodb.find_one(self._collection, {"_id": session_id})
        if doc:
            return Session.from_mongo_dict(doc)
        return None

    def get_by_token_hash(self, token_hash: str) -> Optional[Session]:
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
            return Session.from_mongo_dict(doc)
        return None

    def invalidate(self, session_id: str) -> bool:
        """Invalidate a session."""
        success = self._mongodb.update_one(
            self._collection, {"_id": session_id}, {"is_valid": False}, upsert=False
        )
        if success:
            logger.info("Invalidated session", session_id=session_id)
        return success

    def invalidate_all_for_user(self, user_id: str) -> int:
        """
        Invalidate all sessions for a user.

        Returns count of invalidated sessions.
        """
        # Get all sessions for user
        sessions = self._mongodb.find_many(
            self._collection, {"user_id": user_id, "is_valid": True}, limit=1000
        )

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


class OTPRepository:
    """
    Repository for OTP code management.

    Uses shared_layer MongoDBAdapter for consistent database access.
    """

    COLLECTION_NAME = "otp_codes"

    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        """Initialize with MongoDB adapter."""
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create necessary indexes for OTP collection."""
        # Only create non-TTL indexes here - TTL indexes are created by seed script
        indexes = [
            {"keys": [("phone", 1), ("purpose", 1)], "unique": False},
            # Skip expires_at - TTL index already exists from seed script
        ]
        try:
            self._mongodb.ensure_collection_exists(self._collection, indexes)
        except Exception as e:
            # Ignore index conflicts - indexes may already exist with different options
            logger.warning(
                "Index creation warning", collection=self._collection, error=str(e)
            )

    def create(self, otp: OTPCode) -> OTPCode:
        """
        Create a new OTP code.

        Invalidates any existing OTPs for this phone/purpose.
        """
        # Invalidate existing OTPs for this phone/purpose
        existing = self._mongodb.find_many(
            self._collection,
            {"phone": otp.phone, "purpose": otp.purpose, "is_used": False},
            limit=100,
        )

        for doc in existing:
            doc_id = doc.get("_id")
            if doc_id:
                self._mongodb.update_one(
                    self._collection, {"_id": doc_id}, {"is_used": True}, upsert=False
                )

        # Insert new OTP
        doc = otp.to_mongo_dict()
        self._mongodb.insert_one(self._collection, doc)

        logger.info(
            "Created OTP",
            phone=otp.phone[-4:],  # Log only last 4 digits
            purpose=otp.purpose,
        )
        return otp

    def get_latest(self, phone: str, purpose: str) -> Optional[OTPCode]:
        """Get latest valid OTP for phone and purpose."""
        # Find all valid OTPs and get the most recent
        docs = self._mongodb.find_many(
            self._collection,
            {
                "phone": phone,
                "purpose": purpose,
                "is_used": False,
                "expires_at": {"$gt": datetime.now(timezone.utc)},
            },
            limit=10,
        )

        if not docs:
            return None

        # Sort by created_at descending and get first
        sorted_docs = sorted(
            docs, key=lambda x: x.get("created_at", datetime.min), reverse=True
        )

        if sorted_docs:
            return OTPCode.from_mongo_dict(sorted_docs[0])
        return None

    def increment_attempts(self, phone: str, purpose: str) -> int:
        """
        Increment failed attempts and return new count.
        """
        otp = self.get_latest(phone, purpose)
        if not otp:
            return 0

        new_attempts = otp.attempts + 1

        # Find and update the OTP document
        docs = self._mongodb.find_many(
            self._collection,
            {
                "phone": phone,
                "purpose": purpose,
                "is_used": False,
                "expires_at": {"$gt": datetime.now(timezone.utc)},
            },
            limit=10,
        )

        if docs:
            sorted_docs = sorted(
                docs, key=lambda x: x.get("created_at", datetime.min), reverse=True
            )
            if sorted_docs:
                doc_id = sorted_docs[0].get("_id")
                if doc_id:
                    self._mongodb.update_one(
                        self._collection,
                        {"_id": doc_id},
                        {"attempts": new_attempts},
                        upsert=False,
                    )

        return new_attempts

    def mark_used(self, phone: str, purpose: str) -> bool:
        """Mark OTP as used."""
        docs = self._mongodb.find_many(
            self._collection,
            {"phone": phone, "purpose": purpose, "is_used": False},
            limit=10,
        )

        updated = False
        for doc in docs:
            doc_id = doc.get("_id")
            if doc_id:
                self._mongodb.update_one(
                    self._collection, {"_id": doc_id}, {"is_used": True}, upsert=False
                )
                updated = True

        return updated

    def count_recent(self, phone: str, purpose: str, minutes: int = 60) -> int:
        """
        Count OTPs sent in recent minutes (for rate limiting).
        """
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)

        docs = self._mongodb.find_many(
            self._collection,
            {"phone": phone, "purpose": purpose, "created_at": {"$gt": cutoff}},
            limit=100,
        )

        return len(docs)

    def cleanup_expired(self) -> int:
        """
        Remove expired OTPs.

        Returns count of removed OTPs.
        """
        expired = self._mongodb.find_many(
            self._collection,
            {"expires_at": {"$lt": datetime.now(timezone.utc)}},
            limit=10000,
        )

        count = 0
        for doc in expired:
            doc_id = doc.get("_id")
            if doc_id:
                self._mongodb.delete_one(self._collection, {"_id": doc_id})
                count += 1

        if count > 0:
            logger.info("Cleaned up expired OTPs", count=count)
        return count
