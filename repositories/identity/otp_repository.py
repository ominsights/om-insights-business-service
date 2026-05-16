"""Identity repository shared imports."""

from datetime import datetime, timezone
from typing import Optional

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

from models.identity.entities import OTPCode

logger = StructuredLogger.get_logger("business-service")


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
            logger.warning("Index creation warning", collection=self._collection, error=str(e))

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
                self._mongodb.update_one(self._collection, {"_id": doc_id}, {"is_used": True}, upsert=False)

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
        sorted_docs = sorted(docs, key=lambda x: x.get("created_at", datetime.min), reverse=True)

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
            sorted_docs = sorted(docs, key=lambda x: x.get("created_at", datetime.min), reverse=True)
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
                self._mongodb.update_one(self._collection, {"_id": doc_id}, {"is_used": True}, upsert=False)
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
