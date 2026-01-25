"""
Tool Request Repository
=======================

Data access layer for tool requests.
Follows Repository pattern - single responsibility for data operations.

Design Decisions:
- business_id based (tools are business-specific)
- Supports upvoting by other businesses
- Aggregation queries for admin prioritization
"""

import sys
sys.path.insert(0, '..')

from datetime import datetime
from typing import Optional, List, Dict, Any

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from models.tools.tool_request import ToolRequest, ToolRequestStatus

logger = StructuredLogger.get_logger("business-service")


class ToolRequestRepository:
    """
    Repository for tool request operations.
    
    Responsibilities:
    - CRUD operations for tool requests
    - Query by business, status, etc.
    - Upvote management
    - Aggregation for admin dashboard
    """
    
    def __init__(self, mongodb: MongoDBAdapter, collection_name: str = "tool_requests"):
        """
        Initialize repository.
        
        Args:
            mongodb: MongoDB adapter instance
            collection_name: Collection name for tool requests
        """
        self._mongodb = mongodb
        self._collection_name = collection_name
        self._ensure_indexes()
    
    def _ensure_indexes(self) -> None:
        """Create indexes for efficient queries."""
        try:
            collection = self._mongodb.get_collection(self._collection_name)
            # Index for business's requests
            collection.create_index("business_id")
            # Index for user's requests (for user-level queries)
            collection.create_index("user_id")
            # Index for admin review queue
            collection.create_index("status")
            # Compound index for prioritization
            collection.create_index([("status", 1), ("upvotes", -1), ("created_at", -1)])
            logger.info("Tool request indexes ensured", collection=self._collection_name)
        except Exception as e:
            logger.warning(f"Could not create indexes: {e}")
    
    def create(self, tool_request: ToolRequest) -> ToolRequest:
        """
        Create a new tool request.
        
        Args:
            tool_request: Tool request to create
            
        Returns:
            Created tool request
        """
        collection = self._mongodb.get_collection(self._collection_name)
        doc = tool_request.to_mongo_dict()
        collection.insert_one(doc)
        
        logger.info(
            "Tool request created",
            request_id=tool_request.request_id,
            business_id=tool_request.business_id,
            user_id=tool_request.user_id
        )
        
        return tool_request
    
    def get_by_id(self, request_id: str) -> Optional[ToolRequest]:
        """
        Get tool request by ID.
        
        Args:
            request_id: Request ID
            
        Returns:
            Tool request if found, None otherwise
        """
        collection = self._mongodb.get_collection(self._collection_name)
        doc = collection.find_one({"_id": request_id})
        
        if not doc:
            return None
        
        return ToolRequest.from_mongo_dict(doc)
    
    def get_by_business(
        self,
        business_id: str,
        status: Optional[ToolRequestStatus] = None,
        page: int = 1,
        page_size: int = 20
    ) -> Dict[str, Any]:
        """
        Get tool requests for a business.
        
        Args:
            business_id: Business ID
            status: Optional status filter
            page: Page number (1-indexed)
            page_size: Items per page
            
        Returns:
            Dict with requests, total, page info
        """
        collection = self._mongodb.get_collection(self._collection_name)
        
        query = {"business_id": business_id}
        if status:
            query["status"] = status.value
        
        # Get total count
        total = collection.count_documents(query)
        
        # Get paginated results
        skip = (page - 1) * page_size
        cursor = collection.find(query).sort("created_at", -1).skip(skip).limit(page_size)
        
        requests = [ToolRequest.from_mongo_dict(doc) for doc in cursor]
        
        return {
            "requests": requests,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size
        }
    
    def get_by_user(
        self,
        user_id: str,
        status: Optional[ToolRequestStatus] = None,
        page: int = 1,
        page_size: int = 20
    ) -> Dict[str, Any]:
        """
        Get tool requests by a user.
        
        Args:
            user_id: User ID
            status: Optional status filter
            page: Page number (1-indexed)
            page_size: Items per page
            
        Returns:
            Dict with requests, total, page info
        """
        collection = self._mongodb.get_collection(self._collection_name)
        
        query = {"user_id": user_id}
        if status:
            query["status"] = status.value
        
        total = collection.count_documents(query)
        skip = (page - 1) * page_size
        cursor = collection.find(query).sort("created_at", -1).skip(skip).limit(page_size)
        
        requests = [ToolRequest.from_mongo_dict(doc) for doc in cursor]
        
        return {
            "requests": requests,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size
        }
    
    def update(self, request_id: str, updates: Dict[str, Any]) -> Optional[ToolRequest]:
        """
        Update a tool request.
        
        Args:
            request_id: Request ID
            updates: Fields to update
            
        Returns:
            Updated tool request if found, None otherwise
        """
        collection = self._mongodb.get_collection(self._collection_name)
        
        updates["updated_at"] = datetime.utcnow()
        
        result = collection.find_one_and_update(
            {"_id": request_id},
            {"$set": updates},
            return_document=True
        )
        
        if not result:
            return None
        
        logger.info("Tool request updated", request_id=request_id, updates=list(updates.keys()))
        
        return ToolRequest.from_mongo_dict(result)
    
    def add_upvote(self, request_id: str, business_id: str) -> Optional[ToolRequest]:
        """
        Add an upvote to a tool request.
        
        Args:
            request_id: Request ID
            business_id: Business ID adding the upvote
            
        Returns:
            Updated tool request if successful, None if not found or already upvoted
        """
        collection = self._mongodb.get_collection(self._collection_name)
        
        # Atomic update - only if business hasn't already upvoted
        result = collection.find_one_and_update(
            {
                "_id": request_id,
                "upvoted_by": {"$ne": business_id}  # Not already upvoted
            },
            {
                "$inc": {"upvotes": 1},
                "$push": {"upvoted_by": business_id},
                "$set": {"updated_at": datetime.utcnow()}
            },
            return_document=True
        )
        
        if not result:
            return None
        
        logger.info("Upvote added", request_id=request_id, business_id=business_id)
        
        return ToolRequest.from_mongo_dict(result)
    
    def remove_upvote(self, request_id: str, business_id: str) -> Optional[ToolRequest]:
        """
        Remove an upvote from a tool request.
        
        Args:
            request_id: Request ID
            business_id: Business ID removing the upvote
            
        Returns:
            Updated tool request if successful, None if not found
        """
        collection = self._mongodb.get_collection(self._collection_name)
        
        result = collection.find_one_and_update(
            {
                "_id": request_id,
                "upvoted_by": business_id  # Must have upvoted
            },
            {
                "$inc": {"upvotes": -1},
                "$pull": {"upvoted_by": business_id},
                "$set": {"updated_at": datetime.utcnow()}
            },
            return_document=True
        )
        
        if not result:
            return None
        
        logger.info("Upvote removed", request_id=request_id, business_id=business_id)
        
        return ToolRequest.from_mongo_dict(result)
    
    def delete(self, request_id: str) -> bool:
        """
        Delete a tool request.
        
        Args:
            request_id: Request ID
            
        Returns:
            True if deleted, False if not found
        """
        collection = self._mongodb.get_collection(self._collection_name)
        result = collection.delete_one({"_id": request_id})
        
        if result.deleted_count > 0:
            logger.info("Tool request deleted", request_id=request_id)
            return True
        
        return False
    
    # ═══════════════════════════════════════════════════════════════════════════
    # ADMIN QUERIES
    # ═══════════════════════════════════════════════════════════════════════════
    
    def get_pending_requests(
        self,
        page: int = 1,
        page_size: int = 20,
        sort_by: str = "upvotes"
    ) -> Dict[str, Any]:
        """
        Get pending requests for admin review.
        
        Args:
            page: Page number
            page_size: Items per page
            sort_by: Sort field (upvotes, created_at)
            
        Returns:
            Dict with requests and pagination info
        """
        collection = self._mongodb.get_collection(self._collection_name)
        
        query = {"status": ToolRequestStatus.PENDING.value}
        
        # Sort order
        sort_field = "upvotes" if sort_by == "upvotes" else "created_at"
        sort_order = -1  # Descending
        
        total = collection.count_documents(query)
        skip = (page - 1) * page_size
        
        cursor = collection.find(query).sort(sort_field, sort_order).skip(skip).limit(page_size)
        
        requests = [ToolRequest.from_mongo_dict(doc) for doc in cursor]
        
        return {
            "requests": requests,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size
        }
    
    def get_stats(self) -> Dict[str, int]:
        """
        Get tool request statistics.
        
        Returns:
            Dict with counts by status
        """
        collection = self._mongodb.get_collection(self._collection_name)
        
        pipeline = [
            {"$group": {"_id": "$status", "count": {"$sum": 1}}}
        ]
        
        results = list(collection.aggregate(pipeline))
        
        stats = {
            "total": 0,
            "pending": 0,
            "reviewing": 0,
            "approved": 0,
            "rejected": 0,
            "implemented": 0
        }
        
        for result in results:
            status = result["_id"]
            count = result["count"]
            stats[status] = count
            stats["total"] += count
        
        return stats
