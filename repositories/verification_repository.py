"""
Verification Repository.

Data access layer for OTP verification records.
Uses shared_layer MongoDBAdapter for database operations.
"""

import sys
sys.path.insert(0, '..')

from datetime import datetime
from typing import Optional

from models.verification import OTPVerification, VerificationStatus
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class VerificationRepository:
    """
    Repository for OTP verification records.
    
    Stores temporary verification data during the registration process.
    Uses shared_layer MongoDBAdapter for consistent database access.
    """
    
    COLLECTION_NAME = "verifications"
    
    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        """Initialize with MongoDB adapter."""
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create necessary indexes."""
        indexes = [
            {"keys": [("business_id", 1)], "unique": False},
            # Note: TTL index needs to be created manually in MongoDB
            # as shared_layer doesn't support expireAfterSeconds
        ]
        self._mongodb.ensure_collection_exists(self._collection, indexes)

    def create(self, verification: OTPVerification) -> OTPVerification:
        """
        Create a new verification record.
        
        Replaces any existing record for the same business_id.
        """
        # Delete any existing verification for this business
        self._mongodb.delete_one(self._collection, {"business_id": verification.business_id})
        
        # Insert new record
        doc = verification.model_dump()
        doc["_id"] = verification.business_id
        self._mongodb.insert_one(self._collection, doc)
        
        logger.info(
            "Created verification",
            business_id=verification.business_id,
        )
        return verification

    def get_by_business_id(self, business_id: str) -> Optional[OTPVerification]:
        """Get verification record by business ID."""
        doc = self._mongodb.find_one(self._collection, {"_id": business_id})
        
        if doc:
            doc.pop("_id", None)
            return OTPVerification(**doc)
        return None

    def update(self, verification: OTPVerification) -> Optional[OTPVerification]:
        """Update a verification record."""
        doc = verification.model_dump()
        
        success = self._mongodb.update_one(
            self._collection,
            {"_id": verification.business_id},
            doc,
            upsert=False,
        )
        
        if success:
            return verification
        return None

    def delete(self, business_id: str) -> bool:
        """Delete a verification record."""
        return self._mongodb.delete_one(self._collection, {"_id": business_id})

    def mark_verified(self, business_id: str) -> Optional[OTPVerification]:
        """Mark a verification as successful."""
        success = self._mongodb.update_one(
            self._collection,
            {"_id": business_id},
            {
                "status": VerificationStatus.VERIFIED.value,
                "verified_at": datetime.utcnow(),
            },
            upsert=False,
        )
        
        if success:
            return self.get_by_business_id(business_id)
        return None

    def increment_attempts(self, business_id: str) -> Optional[OTPVerification]:
        """Increment the attempt counter."""
        # Get current verification
        verification = self.get_by_business_id(business_id)
        if not verification:
            return None
        
        # Increment attempts
        new_attempts = verification.attempts + 1
        success = self._mongodb.update_one(
            self._collection,
            {"_id": business_id},
            {"attempts": new_attempts},
            upsert=False,
        )
        
        if success:
            return self.get_by_business_id(business_id)
        return None
