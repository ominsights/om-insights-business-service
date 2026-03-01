"""
Document Service
================

Service for document upload, processing, and management.

Responsibilities:
- Upload documents to S3 (or local storage for dev)
- Create document records in MongoDB
- Track document metadata
- List and delete documents
"""

import sys
sys.path.insert(0, '..')

import os
import uuid
from datetime import datetime
from typing import Optional, Dict, Any, List

import boto3
from botocore.exceptions import ClientError

from shared_layer.logging import StructuredLogger
from config.settings import Settings

logger = StructuredLogger.get_logger("business-service")


class DocumentService:
    """
    Service for document management.
    
    Handles:
    1. Document upload to S3 or local storage
    2. Document metadata in MongoDB
    3. Document listing and deletion
    """
    
    def __init__(
        self,
        mongodb_client,
        settings: Settings,
    ):
        """
        Initialize document service.
        
        Args:
            mongodb_client: MongoDB adapter
            settings: Application settings
        """
        self._db = mongodb_client
        self._settings = settings
        
        # Initialize S3 client if using S3 storage
        self._s3_client = None
        if settings.file_storage_type == "s3":
            self._s3_client = boto3.client(
                's3',
                region_name=settings.aws_region
            )
        
        # Ensure local upload directory exists
        if settings.file_storage_type == "local":
            os.makedirs(settings.local_upload_dir, exist_ok=True)
    
    def upload_document(
        self,
        business_id: str,
        filename: str,
        content: bytes,
        mime_type: str,
    ) -> Dict[str, Any]:
        """
        Upload a document.
        
        Args:
            business_id: Business ID
            filename: Original filename
            content: File content bytes
            mime_type: MIME type
        
        Returns:
            Dict with document_id, filename, url
        """
        document_id = f"doc_{uuid.uuid4().hex[:12]}"
        
        # Generate storage key
        file_ext = filename.split(".")[-1] if "." in filename else "bin"
        storage_key = f"documents/{business_id}/{document_id}.{file_ext}"
        
        # Upload to storage
        url = self._upload_to_storage(storage_key, content, mime_type)
        
        # Create document record
        document = {
            "_id": document_id,
            "document_id": document_id,
            "business_id": business_id,
            "filename": filename,
            "storage_key": storage_key,
            "mime_type": mime_type,
            "size_bytes": len(content),
            "url": url,
            "status": "uploaded",
            "created_at": datetime.utcnow().isoformat(),
            "updated_at": datetime.utcnow().isoformat(),
        }
        
        # Save to MongoDB
        self._db.insert_one("documents", document)
        
        logger.info(
            "Document uploaded",
            component="DocumentService",
            operation="upload_document",
            business_id=business_id,
            document_id=document_id,
            filename=filename,
            size_bytes=len(content)
        )
        
        return {
            "document_id": document_id,
            "filename": filename,
            "url": url,
            "size_bytes": len(content),
        }
    
    def list_documents(
        self,
        business_id: str,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """
        List documents for a business.
        
        Args:
            business_id: Business ID
            page: Page number
            page_size: Items per page
        
        Returns:
            Dict with documents, total, page, page_size
        """
        # Query documents
        query = {"business_id": business_id}
        
        # Get total count
        all_docs = list(self._db.db["documents"].find(query))
        total = len(all_docs)
        
        # Get page
        skip = (page - 1) * page_size
        cursor = self._db.db["documents"].find(query).sort("created_at", -1).skip(skip).limit(page_size)
        
        documents = []
        for doc in cursor:
            documents.append({
                "document_id": doc.get("document_id"),
                "filename": doc.get("filename"),
                "mime_type": doc.get("mime_type"),
                "size_bytes": doc.get("size_bytes"),
                "url": doc.get("url"),
                "status": doc.get("status"),
                "created_at": doc.get("created_at"),
            })
        
        return {
            "documents": documents,
            "total": total,
            "page": page,
            "page_size": page_size
        }
    
    def get_document(
        self,
        document_id: str,
        business_id: str,
    ) -> Optional[Dict[str, Any]]:
        """
        Get document by ID.
        
        Args:
            document_id: Document ID
            business_id: Business ID (for ownership verification)
        
        Returns:
            Document dict if found, None otherwise
        """
        doc = self._db.find_one("documents", {
            "document_id": document_id,
            "business_id": business_id
        })
        
        if not doc:
            return None
        
        return {
            "document_id": doc.get("document_id"),
            "filename": doc.get("filename"),
            "mime_type": doc.get("mime_type"),
            "size_bytes": doc.get("size_bytes"),
            "url": doc.get("url"),
            "status": doc.get("status"),
            "created_at": doc.get("created_at"),
        }
    
    def delete_document(
        self,
        document_id: str,
        business_id: str,
    ) -> bool:
        """
        Delete a document.
        
        Args:
            document_id: Document ID
            business_id: Business ID (for ownership verification)
        
        Returns:
            True if deleted, False if not found
        """
        # Get document first
        doc = self._db.find_one("documents", {
            "document_id": document_id,
            "business_id": business_id
        })
        
        if not doc:
            return False
        
        # Delete from storage
        storage_key = doc.get("storage_key")
        if storage_key:
            self._delete_from_storage(storage_key)
        
        # Delete from MongoDB
        self._db.delete_one("documents", {"document_id": document_id})
        
        logger.info(
            "Document deleted",
            component="DocumentService",
            operation="delete_document",
            business_id=business_id,
            document_id=document_id
        )
        
        return True
    
    def get_storage_usage(self, business_id: str) -> Dict[str, Any]:
        """
        Get storage usage for a business.
        
        Returns:
            Dict with storage_used_bytes, documents_count
        """
        docs = list(self._db.db["documents"].find({"business_id": business_id}))
        
        total_bytes = sum(doc.get("size_bytes", 0) for doc in docs)
        
        return {
            "storage_used_bytes": total_bytes,
            "documents_count": len(docs)
        }
    
    # ═══════════════════════════════════════════════════════════════════════════
    # PRIVATE HELPERS
    # ═══════════════════════════════════════════════════════════════════════════
    
    def _upload_to_storage(self, key: str, content: bytes, mime_type: str) -> str:
        """Upload file to storage (S3 or local)."""
        if self._settings.file_storage_type == "s3":
            return self._upload_to_s3(key, content, mime_type)
        else:
            return self._upload_to_local(key, content)
    
    def _upload_to_s3(self, key: str, content: bytes, mime_type: str) -> str:
        """Upload file to S3."""
        try:
            self._s3_client.put_object(
                Bucket=self._settings.s3_bucket_name,
                Key=key,
                Body=content,
                ContentType=mime_type,
            )
            
            # Generate URL
            url = f"https://{self._settings.s3_bucket_name}.s3.{self._settings.aws_region}.amazonaws.com/{key}"
            return url
            
        except ClientError as e:
            logger.error(
                "S3 upload failed",
                component="DocumentService",
                operation="upload_to_s3",
                error=str(e)
            )
            raise Exception(f"Failed to upload to S3: {str(e)}")
    
    def _upload_to_local(self, key: str, content: bytes) -> str:
        """Upload file to local storage."""
        # Create directory structure
        file_path = os.path.join(self._settings.local_upload_dir, key)
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        
        # Write file
        with open(file_path, 'wb') as f:
            f.write(content)
        
        # Return local URL (for dev)
        return f"/uploads/{key}"
    
    def _delete_from_storage(self, key: str):
        """Delete file from storage."""
        if self._settings.file_storage_type == "s3":
            self._delete_from_s3(key)
        else:
            self._delete_from_local(key)
    
    def _delete_from_s3(self, key: str):
        """Delete file from S3."""
        try:
            self._s3_client.delete_object(
                Bucket=self._settings.s3_bucket_name,
                Key=key
            )
        except ClientError as e:
            logger.warning(
                "S3 delete failed",
                component="DocumentService",
                operation="delete_from_s3",
                error=str(e)
            )
    
    def _delete_from_local(self, key: str):
        """Delete file from local storage."""
        file_path = os.path.join(self._settings.local_upload_dir, key)
        if os.path.exists(file_path):
            os.remove(file_path)
