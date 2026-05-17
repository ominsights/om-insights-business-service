"""
Business Repository.

Data access layer for business entities in MongoDB.
Uses shared_layer MongoDBAdapter for database operations.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import paginated_query

from models.business_profile import Business, BusinessStatus

logger = StructuredLogger.get_logger("business-service")

_ALLOWED_BUSINESS_SORT_FIELDS = {
    "business_name",
    "created_at",
    "domain",
    "status",
    "updated_at",
}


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
        indexes = [
            {"keys": [("business_id", 1)], "unique": True},
            {"keys": [("contact.phone", 1)], "unique": False},
            {"keys": [("status", 1)], "unique": False},
            {"keys": [("status", 1), ("created_at", -1)], "unique": False},
        ]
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

        logger.info(
            "Created business",
            business_id=business.business_id,
            business_name=business.business_name,
        )
        return business

    def get_by_id(self, business_id: str) -> Optional[Business]:
        """
        Get a business by ID.

        Args:
                business_id: Unique business identifier

        Returns:
                Business if found, None otherwise
        """
        doc = self._mongodb.find_one(
            self._collection,
            {"_id": business_id, "is_active": True},
        )

        if doc:
            return Business.from_mongo_dict(doc)
        return None

    def get_by_phone(self, phone: str) -> Optional[Business]:
        """
        Get a business by phone number.

        Args:
                phone: Phone number with country code

        Returns:
                Business if found, None otherwise
        """
        doc = self._mongodb.find_one(self._collection, {"contact.phone": phone, "is_active": True})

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
        updates["updated_at"] = datetime.now(timezone.utc)

        success = self._mongodb.update_one(
            self._collection,
            {"_id": business_id, "is_active": True},
            updates,
            upsert=False,
        )

        if success:
            logger.info("Updated business", business_id=business_id)
            return self.get_by_id(business_id)
        return None

    def update_status(
        self,
        business_id: str,
        new_status: BusinessStatus,
        activated_at: Optional[datetime] = None,
    ) -> Optional[Business]:
        """
        Update business status.

        Args:
                business_id: Business to update
                new_status: New status value
                activated_at: Set activation timestamp (for LIVE status)

        Returns:
                Updated business if found, None otherwise
        """
        updates = {
            "status": new_status.value,
            "updated_at": datetime.now(timezone.utc),
        }

        if activated_at:
            updates["activated_at"] = activated_at

        return self.update(business_id, updates)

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

        success = self._mongodb.update_one(
            self._collection,
            {"_id": business_id, "is_active": True},
            {
                "is_active": False,
                "deleted_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            },
            upsert=False,
        )

        if success:
            logger.info("Soft deleted business", business_id=business_id)
            return True
        return False

    def list_by_status(
        self,
        status: Optional[BusinessStatus] = None,
        limit: int = 50,
        skip: int = 0,
    ) -> List[Business]:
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

        docs = self._mongodb.find_many(
            self._collection,
            query,
            limit=limit,
        )

        return [Business.from_mongo_dict(doc) for doc in docs]

    def count_by_status(self, status: Optional[BusinessStatus] = None) -> int:
        """Count businesses by status."""
        query = {"is_active": True}
        if status:
            query["status"] = status.value

        collection = self._mongodb.get_collection(self._collection)
        return collection.count_documents(query)

    def exists(self, business_id: str) -> bool:
        """Check if a business exists."""
        doc = self._mongodb.find_one(
            self._collection,
            {"_id": business_id, "is_active": True},
            projection={"_id": 1},
        )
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
        Uses native MongoDB sort/skip/limit for efficiency.
        """
        query = {"is_active": True}

        if status:
            query["status"] = status
        if domain:
            query["domain"] = domain
        if city:
            import re as _re

            query["location.city"] = {"$regex": _re.escape(city), "$options": "i"}
        if search:
            import re

            escaped = re.escape(search)
            query["$or"] = [
                {"business_name": {"$regex": escaped, "$options": "i"}},
                {"_id": {"$regex": escaped, "$options": "i"}},
            ]

        collection = self._mongodb.get_collection(self._collection)

        # Keep admin sort fields explicit so user input cannot force slow or
        # surprising collection scans on arbitrary document fields.
        sort_field = sort_by if sort_by in _ALLOWED_BUSINESS_SORT_FIELDS else "created_at"
        sort_direction = -1 if sort_order == "desc" else 1
        paginated_docs, total = paginated_query(
            collection,
            query,
            page=page,
            page_size=page_size,
            sort=[(sort_field, sort_direction)],
        )

        logger.info(
            "Listed businesses",
            total=total,
            page=page,
            page_size=page_size,
            filters={"status": status, "domain": domain, "city": city, "search": search},
        )

        return paginated_docs, total

    def get_statistics(self) -> Dict[str, Any]:
        """Get business statistics using MongoDB aggregation."""
        collection = self._mongodb.get_collection(self._collection)

        # Count by status using aggregation
        status_pipeline = [
            {"$match": {"is_active": True}},
            {"$group": {"_id": "$status", "count": {"$sum": 1}}},
        ]
        status_results = list(collection.aggregate(status_pipeline))
        by_status = {}
        total = 0
        for r in status_results:
            by_status[r["_id"]] = r["count"]
            total += r["count"]

        # Fill missing statuses with 0
        for s in BusinessStatus:
            if s.value not in by_status:
                by_status[s.value] = 0

        # Count by domain using aggregation
        domain_pipeline = [
            {"$match": {"is_active": True}},
            {"$group": {"_id": "$domain", "count": {"$sum": 1}}},
        ]
        domain_results = list(collection.aggregate(domain_pipeline))
        by_domain = {r["_id"]: r["count"] for r in domain_results}

        # Recent registrations using count_documents
        now = datetime.now(timezone.utc)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

        # Calculate week start (Monday)
        days_since_monday = now.weekday()
        week_start = (now - timedelta(days=days_since_monday)).replace(hour=0, minute=0, second=0, microsecond=0)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        base_q = {"is_active": True}
        today_count = collection.count_documents({**base_q, "created_at": {"$gte": today_start}})
        week_count = collection.count_documents({**base_q, "created_at": {"$gte": week_start}})
        month_count = collection.count_documents({**base_q, "created_at": {"$gte": month_start}})

        stats = {
            "total_businesses": total,
            "by_status": by_status,
            "by_domain": by_domain,
            "recent_registrations": {
                "today": today_count,
                "this_week": week_count,
                "this_month": month_count,
            },
        }

        logger.info("Generated business statistics", total=total)
        return stats
