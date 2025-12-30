"""
Business Repository.

Data access layer for business entities in MongoDB.
Uses shared_layer MongoDBAdapter for database operations.
"""

import sys

sys.path.insert(0, '..')

from datetime import datetime
from typing import Optional, List, Dict, Any

from models.business import Business, BusinessStatus
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class BusinessRepository:
    """
    Repository for Business entity CRUD operations.
    
    All database operations for businesses go through this class.
    Uses shared_layer MongoDBAdapter for consistent database access.
    """

    COLLECTION_NAME = "businesses"

    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        """Initialize with MongoDB adapter."""
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create necessary indexes."""
        indexes = [{"keys": [("business_id", 1)], "unique": True}, {"keys": [("contact.whatsapp", 1)], "unique": False},
            {"keys": [("status", 1)], "unique": False},
            {"keys": [("status", 1), ("created_at", -1)], "unique": False}, ]
        self._mongodb.ensure_collection_exists(self._collection, indexes)

    def create(self, business: Business) -> Business:
        """
        Create a new business.
        
        Args:
            business: Business entity to create
            
        Returns:
            Created business with generated ID
            
        Raises:
            ValueError: If business_id already exists
        """
        doc = business.to_mongo_dict()
        result = self._mongodb.insert_one(self._collection, doc)

        if not result:
            # Check if it's a duplicate
            existing = self._mongodb.find_one(self._collection, {"_id": business.business_id})
            if existing:
                raise ValueError(f"Business ID already exists: {business.business_id}")
            raise ValueError("Failed to create business")

        logger.info("Created business", business_id=business.business_id, business_name=business.business_name, )
        return business

    def get_by_id(self, business_id: str) -> Optional[Business]:
        """
        Get a business by ID.
        
        Args:
            business_id: Unique business identifier
            
        Returns:
            Business if found, None otherwise
        """
        doc = self._mongodb.find_one(self._collection, {"_id": business_id, "is_active": True}, )

        if doc:
            return Business.from_mongo_dict(doc)
        return None

    def get_by_whatsapp(self, whatsapp_number: str) -> Optional[Business]:
        """
        Get a business by WhatsApp number.
        
        Args:
            whatsapp_number: WhatsApp number with country code
            
        Returns:
            Business if found, None otherwise
        """
        doc = self._mongodb.find_one(self._collection, {"contact.whatsapp": whatsapp_number, "is_active": True}, )

        if doc:
            return Business.from_mongo_dict(doc)
        return None

    def update(self, business_id: str, updates: Dict[str, Any]) -> Optional[Business]:
        """
        Update a business.
        
        Args:
            business_id: Business to update
            updates: Dictionary of fields to update
            
        Returns:
            Updated business if found, None otherwise
        """
        # Always update the updated_at timestamp
        updates["updated_at"] = datetime.utcnow()

        success = self._mongodb.update_one(self._collection, {"_id": business_id, "is_active": True}, updates,
            upsert=False, )

        if success:
            logger.info("Updated business", business_id=business_id)
            return self.get_by_id(business_id)
        return None

    def update_status(self, business_id: str, new_status: BusinessStatus, activated_at: Optional[datetime] = None, ) -> \
    Optional[Business]:
        """
        Update business status.
        
        Args:
            business_id: Business to update
            new_status: New status value
            activated_at: Set activation timestamp (for LIVE status)
            
        Returns:
            Updated business if found, None otherwise
        """
        updates = {"status": new_status.value, "updated_at": datetime.utcnow(), }

        if activated_at:
            updates["activated_at"] = activated_at

        return self.update(business_id, updates)

    def mark_whatsapp_verified(self, business_id: str) -> Optional[Business]:
        """Mark WhatsApp as verified for a business."""
        return self.update(business_id, {"whatsapp_verified": True})

    def soft_delete(self, business_id: str) -> bool:
        """
        Soft delete a business.
        
        Args:
            business_id: Business to delete
            
        Returns:
            True if deleted, False if not found
        """
        # First check if business exists and is active
        existing = self.get_by_id(business_id)
        if not existing:
            return False
        
        success = self._mongodb.update_one(self._collection, {"_id": business_id, "is_active": True},
            {"is_active": False, "deleted_at": datetime.utcnow(), "updated_at": datetime.utcnow(), }, upsert=False, )

        if success:
            logger.info("Soft deleted business", business_id=business_id)
            return True
        return False

    def list_by_status(self, status: Optional[BusinessStatus] = None, limit: int = 50, skip: int = 0, ) -> List[
        Business]:
        """
        List businesses, optionally filtered by status.
        
        Args:
            status: Filter by status (optional)
            limit: Maximum results to return
            skip: Number of results to skip (pagination)
            
        Returns:
            List of businesses
        """
        query = {"is_active": True}
        if status:
            query["status"] = status.value

        docs = self._mongodb.find_many(self._collection, query, limit=limit, )

        return [Business.from_mongo_dict(doc) for doc in docs]

    def count_by_status(self, status: Optional[BusinessStatus] = None) -> int:
        """Count businesses by status."""
        query = {"is_active": True}
        if status:
            query["status"] = status.value

        # Use find_many and count results (MongoDBAdapter doesn't have count_documents)
        docs = self._mongodb.find_many(self._collection, query, limit=10000)
        return len(docs)

    def exists(self, business_id: str) -> bool:
        """Check if a business exists."""
        doc = self._mongodb.find_one(self._collection, {"_id": business_id, "is_active": True}, projection={"_id": 1}, )
        return doc is not None

    def list_businesses(
        self,
        status: Optional[str] = None,
        domain: Optional[str] = None,
        city: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 10,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> tuple[List[Dict[str, Any]], int]:
        """
        List businesses with filters and pagination.
        
        Args:
            status: Filter by status
            domain: Filter by domain
            city: Filter by city
            search: Search by business name or ID
            page: Page number (1-indexed)
            page_size: Items per page
            sort_by: Field to sort by
            sort_order: Sort order (asc or desc)
            
        Returns:
            Tuple of (businesses list, total count)
        """
        query = {"is_active": True}
        
        if status:
            query["status"] = status
        if domain:
            query["domain"] = domain
        if city:
            query["location.city"] = {"$regex": city, "$options": "i"}
        if search:
            # Search in business name or business ID
            query["$or"] = [
                {"business_name": {"$regex": search, "$options": "i"}},
                {"_id": {"$regex": search, "$options": "i"}},
            ]
        
        # Get total count
        all_docs = self._mongodb.find_many(self._collection, query, limit=10000)
        total = len(all_docs)
        
        # Calculate pagination
        skip = (page - 1) * page_size
        
        # Get paginated results with sorting
        sort_direction = -1 if sort_order == "desc" else 1
        
        # MongoDB adapter doesn't support skip/sort directly, so we'll do it in Python
        sorted_docs = sorted(
            all_docs,
            key=lambda x: x.get(sort_by, datetime.min),
            reverse=(sort_direction == -1)
        )
        
        paginated_docs = sorted_docs[skip:skip + page_size]
        
        logger.info(
            "Listed businesses",
            total=total,
            page=page,
            page_size=page_size,
            filters={"status": status, "domain": domain, "city": city, "search": search}
        )
        
        return paginated_docs, total

    def get_statistics(self) -> Dict[str, Any]:
        """
        Get business statistics for dashboard.
        
        Returns:
            Dictionary with statistics
        """
        # Get all active businesses
        all_businesses = self._mongodb.find_many(
            self._collection,
            {"is_active": True},
            limit=10000
        )
        
        # Count by status
        by_status = {}
        for status in BusinessStatus:
            count = sum(1 for b in all_businesses if b.get("status") == status.value)
            by_status[status.value] = count
        
        # Count by domain
        by_domain = {}
        for business in all_businesses:
            domain = business.get("domain", "unknown")
            by_domain[domain] = by_domain.get(domain, 0) + 1
        
        # Recent registrations
        now = datetime.utcnow()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = week_start.replace(day=week_start.day - week_start.weekday())
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        
        today_count = sum(
            1 for b in all_businesses 
            if b.get("created_at") and b["created_at"] >= today_start
        )
        week_count = sum(
            1 for b in all_businesses 
            if b.get("created_at") and b["created_at"] >= week_start
        )
        month_count = sum(
            1 for b in all_businesses 
            if b.get("created_at") and b["created_at"] >= month_start
        )
        
        stats = {
            "total_businesses": len(all_businesses),
            "by_status": by_status,
            "by_domain": by_domain,
            "recent_registrations": {
                "today": today_count,
                "this_week": week_count,
                "this_month": month_count,
            }
        }
        
        logger.info("Generated business statistics", total=len(all_businesses))
        
        return stats
