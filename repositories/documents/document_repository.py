"""
Document Repository.

Data access layer for document entities in MongoDB.
Uses shared_layer MongoDBAdapter for database operations.

Extracted from DocumentService to enforce the layered architecture:
  Route → Service → Repository → Adapter
Services should NEVER receive MongoDBAdapter directly.
"""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class DocumentRepository:
    """
    Repository for Document entity CRUD operations.

    Wraps the `documents` collection. All queries are scoped
    by business_id for tenant isolation.
    """

    COLLECTION_NAME = "documents"

    def __init__(self, mongodb: MongoDBAdapter, collection_name: Optional[str] = None):
        self._mongodb = mongodb
        self._collection = collection_name or self.COLLECTION_NAME
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        """Create indexes for document queries."""
        indexes = [
            {"keys": [("business_id", 1)], "unique": False},
            {"keys": [("business_id", 1), ("project_id", 1)], "unique": False},
            {"keys": [("document_id", 1)], "unique": True},
            {"keys": [("business_id", 1), ("content_sha256", 1), ("created_at", -1)], "unique": False},
        ]
        try:
            self._mongodb.ensure_collection_exists(self._collection, indexes)
        except Exception as e:
            logger.warning("Document index creation warning", collection=self._collection, error=str(e))

    def insert(self, document: Dict[str, Any]) -> None:
        """Insert a new document record."""
        self._mongodb.insert_one(self._collection, document)

    def find_by_id(self, document_id: str, business_id: str) -> Optional[Dict[str, Any]]:
        """Find document by ID with ownership check."""
        return self._mongodb.find_one(
            self._collection,
            {"document_id": document_id, "business_id": business_id},
        )

    def mark_processing_started(self, document_id: str, business_id: str) -> bool:
        """Mark an owned upload as handed off for parsing."""
        now = datetime.now(timezone.utc)
        result = self._mongodb.db[self._collection].update_one(
            {"document_id": document_id, "business_id": business_id},
            {
                "$set": {
                    "status": "processing",
                    "updated_at": now,
                    "processing_error": None,
                }
            },
        )
        return result.matched_count > 0

    def find_by_ids(self, business_id: str, document_ids: List[str]) -> List[Dict[str, Any]]:
        """Find documents by ID with one business-scoped query."""
        normalized_ids = [document_id for document_id in dict.fromkeys(document_ids) if document_id]
        if not normalized_ids:
            return []
        collection = self._mongodb.db[self._collection]
        return list(
            collection.find(
                {
                    "business_id": business_id,
                    "document_id": {"$in": normalized_ids},
                }
            )
        )

    def find_by_business(
        self,
        business_id: str,
        page: int = 1,
        page_size: int = 20,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """
        List documents for a business with pagination.
        Uses native MongoDB sort/skip/limit.
        """
        query = {"business_id": business_id}
        collection = self._mongodb.db[self._collection]

        total = collection.count_documents(query)
        skip = (page - 1) * page_size
        cursor = collection.find(query).sort("created_at", -1).skip(skip).limit(page_size)

        return list(cursor), total

    def search_by_filename(
        self,
        business_id: str,
        filename: str,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        """Search documents by filename (case-insensitive, regex-safe)."""
        escaped = re.escape(filename)
        collection = self._mongodb.db[self._collection]

        cursor = (
            collection.find(
                {
                    "business_id": business_id,
                    "status": {"$in": ["processed", "completed"]},
                    "filename": {"$regex": escaped, "$options": "i"},
                }
            )
            .sort("created_at", -1)
            .limit(limit)
        )
        return list(cursor)

    def find_recent_duplicate_upload(
        self,
        *,
        business_id: str,
        filename: str,
        content_sha256: str,
        created_after: datetime,
        project_id: str | None = None,
    ) -> Optional[Dict[str, Any]]:
        """Find a likely browser retry/double-submit for the same uploaded file.

        The idempotency window is intentionally short and project-scoped. A
        retry for a project upload must not replay a same-content document from
        another project, and a projectless caller may only replay projectless
        legacy records.
        """
        query: Dict[str, Any] = {
            "business_id": business_id,
            "filename": filename,
            "content_sha256": content_sha256,
            "created_at": {"$gte": created_after},
        }
        if project_id:
            query["project_id"] = project_id
        else:
            query["$or"] = [
                {"project_id": {"$exists": False}},
                {"project_id": None},
            ]
        cursor = self._mongodb.db[self._collection].find(query).sort("created_at", -1).limit(1)
        return next(iter(cursor), None)

    def find_chunks_by_document(self, document_id: str, business_id: str) -> List[Dict[str, Any]]:
        """Find parsed chunks for a document with a strict business ownership check."""
        collection = self._mongodb.db["document_chunks"]
        queries = [
            {"document_id": document_id, "business_id": business_id},
            {"metadata.document_id": document_id, "metadata.business_id": business_id},
        ]
        chunks: List[Dict[str, Any]] = []
        seen_ids = set()
        for query in queries:
            cursor = collection.find(query, {"embedding": 0, "vector": 0})
            for chunk in cursor:
                chunk_id = str(chunk.get("_id") or chunk.get("id") or "")
                if chunk_id and chunk_id in seen_ids:
                    continue
                if chunk_id:
                    seen_ids.add(chunk_id)
                chunks.append(chunk)

        def chunk_order(chunk: Dict[str, Any]) -> int:
            metadata = chunk.get("metadata") if isinstance(chunk.get("metadata"), dict) else {}
            value = chunk.get("chunk_index", metadata.get("chunk_index", 0))
            try:
                return int(value)
            except (TypeError, ValueError):
                return 0

        return sorted(chunks, key=chunk_order)

    def delete(self, document_id: str, business_id: str) -> bool:
        """Delete a document by ID with ownership check."""
        result = self._mongodb.db[self._collection].delete_one({"document_id": document_id, "business_id": business_id})
        return result.deleted_count > 0

    def delete_chunks(self, document_id: str, business_id: str) -> int:
        """Delete retrievable chunks for a document with tenant scoping.

        Supports both the current flat FP schema and older metadata-nested
        chunk shapes. Deletion cleanup is part of the document trust contract:
        once BS says a document is deleted, MCP must not retrieve its chunks.
        """
        result = self._mongodb.db["document_chunks"].delete_many(
            {
                "$or": [
                    {"document_id": document_id, "business_id": business_id},
                    {"document_id": document_id, "target_business_id": business_id},
                    {"metadata.document_id": document_id, "metadata.business_id": business_id},
                    {"metadata.document_id": document_id, "metadata.target_business_id": business_id},
                ]
            }
        )
        return result.deleted_count

    def find_by_project(self, project_id: str, business_id: str) -> List[Dict[str, Any]]:
        """Return project documents before project-level cascade cleanup."""
        cursor = self._mongodb.db[self._collection].find(
            {"project_id": project_id, "business_id": business_id},
            {
                "document_id": 1,
                "_id": 1,
                "filename": 1,
                "metadata": 1,
                "mime_type": 1,
                "status": 1,
                "project_id": 1,
            },
        )
        return list(cursor)

    def delete_by_project(self, project_id: str, business_id: str) -> int:
        """Delete all documents in a project. Returns count deleted."""
        result = self._mongodb.db[self._collection].delete_many({"project_id": project_id, "business_id": business_id})
        return result.deleted_count

    def get_storage_usage(self, business_id: str) -> Dict[str, Any]:
        """Get storage usage stats for a business."""
        collection = self._mongodb.db[self._collection]
        pipeline = [
            {"$match": {"business_id": business_id}},
            {
                "$group": {
                    "_id": None,
                    "total_bytes": {"$sum": "$size_bytes"},
                    "count": {"$sum": 1},
                }
            },
        ]
        result = list(collection.aggregate(pipeline))
        if result:
            return {
                "storage_used_bytes": result[0]["total_bytes"],
                "documents_count": result[0]["count"],
            }
        return {"storage_used_bytes": 0, "documents_count": 0}

    def update_project_timestamp(self, project_id: str, business_id: str) -> None:
        """Refresh a project's updated_at after document changes."""
        self._mongodb.db["projects"].update_one(
            {"project_id": project_id, "business_id": business_id},
            {"$set": {"updated_at": datetime.now(timezone.utc)}},
        )

    def find_project_name(self, project_id: str, business_id: str) -> Optional[Dict[str, Any]]:
        """Look up a project's name for display purposes."""
        return self._mongodb.db["projects"].find_one(
            {"project_id": project_id, "business_id": business_id},
            {"name": 1},
        )
