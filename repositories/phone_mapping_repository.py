"""
Phone Mapping Repository.

Data access layer for phone → business_id mapping in MongoDB.
Replaces DynamoDB for simpler architecture and better visibility.
"""

from datetime import datetime
from typing import Optional, Dict, Any

import sys
sys.path.insert(0, '..')
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class PhoneMappingRepository:
    """
    Repository for phone → business_id mapping.
    
    This collection enables fast lookup of business_id from WhatsApp number
    when messages arrive via the Channel Gateway.
    
    Collection: phone_mapping
    Schema:
    - _id: phone_number (String, e.g., "+919876543210")
    - business_id: Business identifier
    - business_name: Business display name
    - status: active, suspended, deleted
    - created_at: Creation timestamp
    - updated_at: Last update timestamp
    """
    
    COLLECTION_NAME = "phone_mapping"
    
    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        """Initialize with MongoDB adapter."""
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create necessary indexes."""
        indexes = [
            {"keys": [("business_id", 1)], "unique": False},
            {"keys": [("status", 1)], "unique": False},
        ]
        self._mongodb.ensure_collection_exists(self._collection, indexes)

    def create_mapping(
        self,
        phone_number: str,
        business_id: str,
        business_name: str,
    ) -> bool:
        """
        Create a phone → business mapping.
        
        Called after successful OTP verification.
        
        Args:
            phone_number: WhatsApp number with country code
            business_id: Business identifier
            business_name: Business display name
            
        Returns:
            True if created successfully
        """
        now = datetime.utcnow()
        
        doc = {
            "_id": phone_number,
            "phone_number": phone_number,
            "business_id": business_id,
            "business_name": business_name,
            "status": "active",
            "created_at": now,
            "updated_at": now,
        }
        
        # Check if already exists
        existing = self._mongodb.find_one(self._collection, {"_id": phone_number})
        if existing:
            logger.warning(
                f"Phone mapping already exists",
                phone_number=phone_number,
                existing_business_id=existing.get("business_id"),
            )
            return False
        
        result = self._mongodb.insert_one(self._collection, doc)
        
        if result:
            logger.info(
                f"Created phone mapping",
                phone_number=phone_number,
                business_id=business_id,
            )
            return True
        
        return False

    def get_business_id(self, phone_number: str) -> Optional[str]:
        """
        Get business_id for a phone number.
        
        Used by Channel Gateway to route incoming messages.
        
        Args:
            phone_number: WhatsApp number with country code
            
        Returns:
            business_id if found and active, None otherwise
        """
        doc = self._mongodb.find_one(
            self._collection,
            {"_id": phone_number, "status": "active"},
            projection={"business_id": 1},
        )
        
        if doc:
            return doc.get("business_id")
        
        return None

    def get_by_phone(self, phone_number: str) -> Optional[Dict[str, Any]]:
        """Get full mapping record by phone number."""
        return self._mongodb.find_one(self._collection, {"_id": phone_number})

    def get_by_business_id(self, business_id: str) -> Optional[Dict[str, Any]]:
        """Get mapping record by business_id."""
        return self._mongodb.find_one(
            self._collection,
            {"business_id": business_id, "status": "active"},
        )

    def update_status(self, phone_number: str, status: str) -> bool:
        """
        Update the status of a phone mapping.
        
        Args:
            phone_number: WhatsApp number
            status: New status (active, suspended, deleted)
            
        Returns:
            True if updated successfully
        """
        success = self._mongodb.update_one(
            self._collection,
            {"_id": phone_number},
            {"status": status, "updated_at": datetime.utcnow()},
            upsert=False,
        )
        
        if success:
            logger.info(
                f"Updated phone mapping status",
                phone_number=phone_number,
                status=status,
            )
        
        return success

    def delete_mapping(self, phone_number: str) -> bool:
        """Soft delete a phone mapping."""
        return self.update_status(phone_number, "deleted")

    def activate_mapping(self, phone_number: str) -> bool:
        """Activate a phone mapping."""
        return self.update_status(phone_number, "active")

    def suspend_mapping(self, phone_number: str) -> bool:
        """Suspend a phone mapping."""
        return self.update_status(phone_number, "suspended")
