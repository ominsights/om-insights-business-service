"""Identity repository shared imports."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import paginated_query

from models.identity.entities import User, UserStatus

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
            existing_email = self._mongodb.find_one(self._collection, {"email": user.email})
            if existing_email:
                raise ValueError(f"Email already exists: {user.email}")

            existing_phone = self._mongodb.find_one(self._collection, {"phone": user.phone})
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

        success = self._mongodb.update_one(self._collection, {"_id": user_id}, updates, upsert=False)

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
        return self.update(user_id, {"is_verified": True, "status": UserStatus.VERIFIED.value})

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

        paginated_docs, total = paginated_query(
            collection,
            query,
            page=page,
            page_size=page_size,
            sort=[("created_at", -1)],
        )

        logger.info("Listed users", total=total, page=page, page_size=page_size)

        return paginated_docs, total
