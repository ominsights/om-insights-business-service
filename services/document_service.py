"""
Document Service
================

Service for document upload, processing, and management.

Responsibilities:
- Upload documents to S3
- Create document records in MongoDB
- Queue documents for processing
- Track processing status
- Manage document chunks
- Invalidate query cache on changes
"""

import sys
sys.path.insert(0, '..')

import uuid
import hashlib
from datetime import datetime
from typing import Optional, Dict, Any, List, Tuple

from models.pivot.document import Document, DocumentChunk, DocumentStatus, DocumentMetadata
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class DocumentService:
    """
    Service for document management.
    
    Handles:
    1. Document upload to S3
    2. Document metadata in MongoDB
    3. Processing queue management
    4. Chunk management
    5. Cache invalidation
    """
    
    def __init__(
        self,
        mongodb_client,
        s3_client,
        cache_invalidation_url: Optional[str] = None,
    ):
        """
        Initialize document service.
        
        Args:
            mongodb_client: MongoDB client
            s3_client: S3 client for file storage
            cache_invalidation_url: URL to call for cache invalidation
        """
        self._db = mongodb_client
        self._s3 = s3_client
        self._cache_url = cache_invalidation_url
        
        # Collection references
        self._documents = self._db["documents"]
        self._chunks = self._db["document_chunks"]
    
    async def upload_document(
        self,
        user_id: str,
        filename: str,
        content: bytes,
        mime_type: str,
        tags: List[str] = None,
        folder: Optional[str] = None,
    ) -> Document:
        """
        Upload a document.
        
        Steps:
        1. Generate document ID
        2. Upload to S3
        3. Create document record
        4. Queue for processing
        5. Invalidate user's query cache
        
        Args:
            user_id: Owner user ID
            filename: Original filename
            content: File content bytes
            mime_type: MIME type
            tags: Optional tags
            folder: Optional folder
        
        Returns:
            Created Document object
        """
        document_id = f"doc_{uuid.uuid4().hex[:12]}"
        
        # Generate S3 key
        file_ext = filename.split(".")[-1] if "." in filename else "bin"
        s3_key = f"documents/{user_id}/{document_id}.{file_ext}"
        
        # Upload to S3
        await self._upload_to_s3(s3_key, content, mime_type)
        
        # Create document record
        document = Document(
            document_id=document_id,
            user_id=user_id,
            filename=f"{document_id}.{file_ext}",
            original_filename=filename,
            mime_type=mime_type,
            size_bytes=len(content),
            s3_key=s3_key,
            processing_status=DocumentStatus.PENDING,
            tags=tags or [],
            folder=folder,
        )
        
        # Save to MongoDB
        await self._documents.insert_one(document.to_mongo_dict())
        
        # Queue for processing (async)
        await self._queue_for_processing(document_id)
        
        # Invalidate cache (async, fire-and-forget)
        await self._invalidate_user_cache(user_id, "document_upload")
        
        logger.info(
            "Document uploaded",
            extra={
                "user_id": user_id,
                "document_id": document_id,
                "filename": filename,
                "size_bytes": len(content)
            }
        )
        
        return document
    
    async def get_document(
        self,
        document_id: str,
        user_id: str,
    ) -> Optional[Document]:
        """
        Get document by ID.
        
        Args:
            document_id: Document ID
            user_id: User ID (for ownership verification)
        
        Returns:
            Document if found and owned by user, None otherwise
        """
        doc = await self._documents.find_one({
            "_id": document_id,
            "user_id": user_id
        })
        
        if not doc:
            return None
        
        return Document.from_mongo_dict(doc)
    
    async def list_documents(
        self,
        user_id: str,
        folder: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """
        List user's documents with pagination.
        
        Args:
            user_id: User ID
            folder: Filter by folder
            status: Filter by processing status
            search: Search in filename
            page: Page number
            page_size: Items per page
        
        Returns:
            Dict with documents, total, page, page_size
        """
        # Build query
        query = {"user_id": user_id}
        
        if folder:
            query["folder"] = folder
        if status:
            query["processing_status"] = status
        if search:
            query["original_filename"] = {"$regex": search, "$options": "i"}
        
        # Count total
        total = await self._documents.count_documents(query)
        
        # Get page
        skip = (page - 1) * page_size
        cursor = self._documents.find(query).sort("created_at", -1).skip(skip).limit(page_size)
        
        documents = []
        async for doc in cursor:
            documents.append(Document.from_mongo_dict(doc))
        
        return {
            "documents": documents,
            "total": total,
            "page": page,
            "page_size": page_size
        }
    
    async def update_document(
        self,
        document_id: str,
        user_id: str,
        tags: Optional[List[str]] = None,
        folder: Optional[str] = None,
    ) -> Optional[Document]:
        """
        Update document metadata.
        
        Args:
            document_id: Document ID
            user_id: User ID (for ownership verification)
            tags: New tags (if provided)
            folder: New folder (if provided)
        
        Returns:
            Updated Document if found, None otherwise
        """
        updates = {"updated_at": datetime.utcnow()}
        
        if tags is not None:
            updates["tags"] = tags
        if folder is not None:
            updates["folder"] = folder
        
        result = await self._documents.find_one_and_update(
            {"_id": document_id, "user_id": user_id},
            {"$set": updates},
            return_document=True
        )
        
        if not result:
            return None
        
        return Document.from_mongo_dict(result)
    
    async def delete_document(
        self,
        document_id: str,
        user_id: str,
    ) -> bool:
        """
        Delete a document and all its chunks.
        
        Args:
            document_id: Document ID
            user_id: User ID (for ownership verification)
        
        Returns:
            True if deleted, False if not found
        """
        # Get document first
        doc = await self.get_document(document_id, user_id)
        if not doc:
            return False
        
        # Delete from S3
        await self._delete_from_s3(doc.s3_key)
        
        # Delete chunks
        await self._chunks.delete_many({"document_id": document_id})
        
        # Delete document
        await self._documents.delete_one({"_id": document_id})
        
        # Invalidate cache
        await self._invalidate_user_cache(user_id, "document_delete")
        
        logger.info(
            "Document deleted",
            extra={
                "user_id": user_id,
                "document_id": document_id
            }
        )
        
        return True
    
    async def get_user_storage_usage(self, user_id: str) -> Dict[str, Any]:
        """
        Get user's storage usage.
        
        Returns:
            Dict with storage_used_bytes, documents_count
        """
        pipeline = [
            {"$match": {"user_id": user_id}},
            {"$group": {
                "_id": None,
                "total_bytes": {"$sum": "$size_bytes"},
                "count": {"$sum": 1}
            }}
        ]
        
        result = await self._documents.aggregate(pipeline).to_list(1)
        
        if not result:
            return {"storage_used_bytes": 0, "documents_count": 0}
        
        return {
            "storage_used_bytes": result[0]["total_bytes"],
            "documents_count": result[0]["count"]
        }
    
    async def get_user_folders(self, user_id: str) -> List[str]:
        """Get distinct folders for a user."""
        folders = await self._documents.distinct("folder", {"user_id": user_id})
        return [f for f in folders if f]  # Filter out None/empty
    
    # ═══════════════════════════════════════════════════════════════════════════
    # PRIVATE HELPERS
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _upload_to_s3(self, key: str, content: bytes, mime_type: str):
        """Upload file to S3."""
        # TODO: Implement S3 upload
        logger.debug(f"Would upload to S3: {key}")
    
    async def _delete_from_s3(self, key: str):
        """Delete file from S3."""
        # TODO: Implement S3 delete
        logger.debug(f"Would delete from S3: {key}")
    
    async def _queue_for_processing(self, document_id: str):
        """Queue document for processing."""
        # TODO: Send to SQS or invoke Lambda
        logger.debug(f"Would queue for processing: {document_id}")
    
    async def _invalidate_user_cache(self, user_id: str, reason: str):
        """Invalidate user's query cache."""
        if not self._cache_url:
            logger.debug(f"Cache invalidation skipped (no URL): {user_id}")
            return
        
        # TODO: Call Context Engine cache invalidation endpoint
        logger.info(
            "Cache invalidation triggered",
            extra={"user_id": user_id, "reason": reason}
        )
