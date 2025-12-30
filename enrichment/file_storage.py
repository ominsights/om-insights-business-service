"""
File Storage Service.

Handles file uploads with S3 (preferred) or local storage (fallback).
"""

import os
import uuid
from pathlib import Path
from datetime import datetime
from typing import Optional, BinaryIO
import logging

from .models import UploadedDocument
from .config import (
    FILE_STORAGE_TYPE,
    S3_BUCKET_NAME,
    LOCAL_UPLOAD_DIR,
    MAX_FILE_SIZE_MB,
    ALLOWED_FILE_TYPES,
)

logger = logging.getLogger(__name__)

# Try to import boto3 for S3
try:
    import boto3
    from botocore.exceptions import ClientError
    BOTO3_AVAILABLE = True
except ImportError:
    BOTO3_AVAILABLE = False
    logger.warning("boto3 not installed. S3 storage will not be available.")


class FileStorageService:
    """
    Handles file uploads to S3 or local storage.
    
    Automatically falls back to local storage if S3 is not available.
    """

    def __init__(
        self,
        storage_type: Optional[str] = None,
        s3_bucket: Optional[str] = None,
        local_dir: Optional[str] = None,
    ):
        """
        Initialize file storage.

        Args:
            storage_type: "s3" or "local" (defaults to config)
            s3_bucket: S3 bucket name (defaults to config)
            local_dir: Local upload directory (defaults to config)
        """
        self.storage_type = storage_type or FILE_STORAGE_TYPE
        self.s3_bucket = s3_bucket or S3_BUCKET_NAME
        self.local_dir = Path(local_dir or LOCAL_UPLOAD_DIR)
        
        # Check if S3 is available
        if self.storage_type == "s3":
            if not BOTO3_AVAILABLE:
                logger.warning("boto3 not available, falling back to local storage")
                self.storage_type = "local"
            else:
                # Try to create S3 client
                try:
                    self.s3_client = boto3.client("s3")
                    # Test connection
                    self.s3_client.head_bucket(Bucket=self.s3_bucket)
                    logger.info(f"Using S3 storage: {self.s3_bucket}")
                except Exception as e:
                    logger.warning(f"S3 not available ({e}), falling back to local storage")
                    self.storage_type = "local"
        
        # Ensure local directory exists
        if self.storage_type == "local":
            self.local_dir.mkdir(parents=True, exist_ok=True)
            logger.info(f"Using local storage: {self.local_dir}")

    async def upload_file(
        self,
        file_content: bytes,
        filename: str,
        content_type: str,
        business_id: str,
    ) -> UploadedDocument:
        """
        Upload a file and return document metadata.

        Args:
            file_content: File content as bytes
            filename: Original filename
            content_type: MIME type
            business_id: Business ID for organizing files

        Returns:
            UploadedDocument with URL and metadata

        Raises:
            ValueError: If file type not allowed or too large
        """
        # Validate content type
        if content_type not in ALLOWED_FILE_TYPES:
            raise ValueError(f"File type not allowed: {content_type}. Allowed: {ALLOWED_FILE_TYPES}")

        # Validate file size
        size_bytes = len(file_content)
        max_bytes = MAX_FILE_SIZE_MB * 1024 * 1024
        if size_bytes > max_bytes:
            raise ValueError(f"File too large: {size_bytes / 1024 / 1024:.1f}MB. Max: {MAX_FILE_SIZE_MB}MB")

        # Generate unique document ID
        document_id = f"doc_{uuid.uuid4().hex[:12]}"
        
        # Get file extension
        ext = Path(filename).suffix or self._get_extension(content_type)
        
        # Upload to storage
        if self.storage_type == "s3":
            url = await self._upload_to_s3(
                file_content, document_id, ext, content_type, business_id
            )
        else:
            url = await self._upload_to_local(
                file_content, document_id, ext, business_id
            )

        return UploadedDocument(
            document_id=document_id,
            filename=filename,
            url=url,
            content_type=content_type,
            size_bytes=size_bytes,
            uploaded_at=datetime.utcnow(),
        )

    async def _upload_to_s3(
        self,
        content: bytes,
        document_id: str,
        ext: str,
        content_type: str,
        business_id: str,
    ) -> str:
        """Upload file to S3."""
        key = f"documents/{business_id}/{document_id}{ext}"
        
        try:
            self.s3_client.put_object(
                Bucket=self.s3_bucket,
                Key=key,
                Body=content,
                ContentType=content_type,
            )
            
            url = f"s3://{self.s3_bucket}/{key}"
            logger.info(f"Uploaded to S3: {url}")
            return url
            
        except ClientError as e:
            logger.error(f"S3 upload failed: {e}")
            raise

    async def _upload_to_local(
        self,
        content: bytes,
        document_id: str,
        ext: str,
        business_id: str,
    ) -> str:
        """Upload file to local storage."""
        # Create business directory
        business_dir = self.local_dir / business_id
        business_dir.mkdir(parents=True, exist_ok=True)
        
        # Write file
        filepath = business_dir / f"{document_id}{ext}"
        filepath.write_bytes(content)
        
        url = str(filepath.absolute())
        logger.info(f"Uploaded to local: {url}")
        return url

    async def delete_file(self, url: str) -> bool:
        """
        Delete a file from storage.

        Args:
            url: File URL (S3 or local path)

        Returns:
            True if deleted, False otherwise
        """
        try:
            if url.startswith("s3://"):
                # Parse S3 URL
                parts = url.replace("s3://", "").split("/", 1)
                bucket = parts[0]
                key = parts[1] if len(parts) > 1 else ""
                
                self.s3_client.delete_object(Bucket=bucket, Key=key)
                logger.info(f"Deleted from S3: {url}")
            else:
                # Local file
                filepath = Path(url)
                if filepath.exists():
                    filepath.unlink()
                    logger.info(f"Deleted local file: {url}")
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to delete file {url}: {e}")
            return False

    async def get_file(self, url: str) -> Optional[bytes]:
        """
        Get file content from storage.

        Args:
            url: File URL (S3 or local path)

        Returns:
            File content as bytes, or None if not found
        """
        try:
            if url.startswith("s3://"):
                # Parse S3 URL
                parts = url.replace("s3://", "").split("/", 1)
                bucket = parts[0]
                key = parts[1] if len(parts) > 1 else ""
                
                response = self.s3_client.get_object(Bucket=bucket, Key=key)
                return response["Body"].read()
            else:
                # Local file
                filepath = Path(url)
                if filepath.exists():
                    return filepath.read_bytes()
                return None
                
        except Exception as e:
            logger.error(f"Failed to get file {url}: {e}")
            return None

    def _get_extension(self, content_type: str) -> str:
        """Get file extension from content type."""
        extensions = {
            "application/pdf": ".pdf",
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/jpg": ".jpg",
        }
        return extensions.get(content_type, ".bin")


# Global instance
_file_storage: Optional[FileStorageService] = None


def get_file_storage() -> FileStorageService:
    """Get or create file storage service instance."""
    global _file_storage
    if _file_storage is None:
        _file_storage = FileStorageService()
    return _file_storage
