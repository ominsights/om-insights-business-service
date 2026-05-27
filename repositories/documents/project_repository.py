"""
Project Repository.

Data access layer for project entities in MongoDB.
Uses shared_layer MongoDBAdapter for database operations.

Extracted from ProjectService to enforce the layered architecture:
  Route → Service → Repository → Adapter
"""

from typing import Any, Dict, List, Optional

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class ProjectRepository:
    """
    Repository for Project entity CRUD operations.

    Wraps the `projects` collection. All queries are scoped
    by business_id for tenant isolation.
    """

    COLLECTION_NAME = "projects"

    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create indexes for project queries."""
        indexes = [
            {"keys": [("business_id", 1)], "unique": False},
            {"keys": [("business_id", 1), ("is_default", 1)], "unique": False},
            {"keys": [("project_id", 1)], "unique": True},
        ]
        try:
            self._mongodb.ensure_collection_exists(self._collection, indexes)
        except Exception as e:
            logger.warning("Project index creation warning", collection=self._collection, error=str(e))

    def insert(self, project: Dict[str, Any]) -> None:
        """Insert a new project record."""
        self._mongodb.insert_one(self._collection, project)

    def find_by_id(self, project_id: str, business_id: str) -> Optional[Dict[str, Any]]:
        """Find project by ID with ownership check."""
        return self._mongodb.find_one(
            self._collection,
            {"project_id": project_id, "business_id": business_id},
        )

    def find_default(self, business_id: str) -> Optional[Dict[str, Any]]:
        """Find the default project for a business."""
        return self._mongodb.find_one(
            self._collection,
            {"business_id": business_id, "is_default": True},
        )

    def find_by_business_with_documents(
        self,
        business_id: str,
        documents_limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get all projects with nested documents using $lookup aggregation.
        Single server-side join — O(1) round trips.
        """
        collection = self._mongodb.db[self._collection]
        document_pipeline: List[Dict[str, Any]] = [
            {
                "$match": {
                    "$expr": {
                        "$and": [
                            {"$eq": ["$project_id", "$$project_id"]},
                            {"$eq": ["$business_id", "$$business_id"]},
                        ]
                    }
                }
            },
            {"$sort": {"created_at": -1}},
        ]
        if documents_limit is not None:
            document_pipeline.append({"$limit": documents_limit})
        document_pipeline.append(
            {
                "$project": {
                    "_id": 0,
                    "document_id": 1,
                    "filename": 1,
                    "size_bytes": 1,
                    "created_at": 1,
                    "status": 1,
                    "processing_error": 1,
                }
            }
        )

        pipeline = [
            {"$match": {"business_id": business_id}},
            {"$sort": {"is_default": -1, "updated_at": -1}},
            {
                "$lookup": {
                    "from": "documents",
                    "let": {"project_id": "$project_id", "business_id": "$business_id"},
                    "pipeline": document_pipeline,
                    "as": "documents",
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "id": "$project_id",
                    "name": 1,
                    "description": 1,
                    "tags": 1,
                    "is_default": {"$ifNull": ["$is_default", False]},
                    "updated_at": 1,
                    "documents": 1,
                }
            },
        ]
        return list(collection.aggregate(pipeline))

    def delete(self, project_id: str, business_id: str) -> bool:
        """Delete a project. Returns True if deleted."""
        result = self._mongodb.db[self._collection].delete_one({"project_id": project_id, "business_id": business_id})
        return result.deleted_count > 0
