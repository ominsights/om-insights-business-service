"""
File Storage Service.

Handles file uploads with S3 (preferred) or local storage (fallback).
"""

import uuid
from pathlib import Path
from datetime import datetime
from typing import Optional

from .models import UploadedDocument
from .config import (
    FILE_STORAGE_TYPE,
    S3_BUCKET_NAME,
    LOCAL_UPLOAD_DIR,
    MAX_FILE_SIZE_MB,
    ALLOWED_FILE_TYPES,
)

# Use shared_layer for logging and exceptions
from shared_layer.logging import StructuredLogger, log_operation
from shared_layer.exceptions import OmInsightsException

logger = StructuredLogger.get_logger("enrichment")


class FileStorageException(OmInsightsException):
    """Exception raised during file storage operations."""
    
    def __init__(
        self,
        message: str,
        error_code: Optional[str] = None,
        **kwargs
    ):
        """Initialize with optional error_code for API responses."""
        self.error_code = error_code
        # Map 'context' to 'details' for OmInsightsException compatibility
        if 'context' in kwargs:
            kwargs['details'] = kwargs.pop('context')
        super().__init__(message=message, **kwargs)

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
                logger.warning(
                    "boto3 not available, falling back to local storage",
                    component="FileStorageService",
                    operation="init_fallback"
                )
                self.storage_type = "local"
            else:
                # Try to create S3 client
                try:
                    self.s3_client = boto3.client("s3")
                    # Test connection
                    self.s3_client.head_bucket(Bucket=self.s3_bucket)
                    logger.info(
                        "Using S3 storage",
                        component="FileStorageService",
                        operation="init_s3",
                        bucket=self.s3_bucket
                    )
                except Exception as e:
                    logger.warning(
                        "S3 not available, falling back to local storage",
                        component="FileStorageService",
                        operation="init_fallback",
                        error_type=type(e).__name__
                    )
                    self.storage_type = "local"
        
        # Ensure local directory exists
        if self.storage_type == "local":
            self.local_dir.mkdir(parents=True, exist_ok=True)
            logger.info(
                "Using local storage",
                component="FileStorageService",
                operation="init_local",
                storage_path=str(self.local_dir)
            )

    @log_operation(component="FileStorageService")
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
            FileStorageException: If file type not allowed or too large
        """
        # Validate content type
        if content_type not in ALLOWED_FILE_TYPES:
            logger.warning(
                "File type not allowed",
                component="FileStorageService",
                operation="upload_validation_failed",
                content_type=content_type,
                allowed_types=list(ALLOWED_FILE_TYPES)
            )
            raise FileStorageException(
                message="File type not allowed",
                error_code="FILE_TYPE_NOT_ALLOWED",
                context={"content_type": content_type, "allowed": list(ALLOWED_FILE_TYPES)}
            )

        # Validate file size
        size_bytes = len(file_content)
        max_bytes = MAX_FILE_SIZE_MB * 1024 * 1024
        if size_bytes > max_bytes:
            logger.warning(
                "File too large",
                component="FileStorageService",
                operation="upload_validation_failed",
                size_mb=round(size_bytes / 1024 / 1024, 2),
                max_size_mb=MAX_FILE_SIZE_MB
            )
            raise FileStorageException(
                message="File too large",
                error_code="FILE_TOO_LARGE",
                context={"size_mb": round(size_bytes / 1024 / 1024, 2), "max_mb": MAX_FILE_SIZE_MB}
            )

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

        logger.info(
            "File uploaded successfully",
            component="FileStorageService",
            operation="upload_complete",
            document_id=document_id,
            content_type=content_type,
            size_bytes=size_bytes,
            storage_type=self.storage_type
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
            logger.debug(
                "Uploaded to S3",
                component="FileStorageService",
                operation="s3_upload",
                document_id=document_id,
                bucket=self.s3_bucket
            )
            return url
            
        except ClientError as e:
            logger.error(
                "S3 upload failed",
                component="FileStorageService",
                operation="s3_upload_failed",
                document_id=document_id,
                error_type=type(e).__name__
            )
            raise FileStorageException(
                message="S3 upload failed",
                error_code="S3_UPLOAD_ERROR",
                context={"document_id": document_id}
            ) from e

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
        logger.debug(
            "Uploaded to local storage",
            component="FileStorageService",
            operation="local_upload",
            document_id=document_id
        )
        return url

    @log_operation(component="FileStorageService")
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
                logger.info(
                    "Deleted from S3",
                    component="FileStorageService",
                    operation="s3_delete"
                )
            else:
                # Local file
                filepath = Path(url)
                if filepath.exists():
                    filepath.unlink()
                    logger.info(
                        "Deleted local file",
                        component="FileStorageService",
                        operation="local_delete"
                    )
            
            return True
            
        except Exception as e:
            logger.error(
                "Failed to delete file",
                component="FileStorageService",
                operation="delete_failed",
                error_type=type(e).__name__
            )
            return False

    @log_operation(component="FileStorageService")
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
            logger.error(
                "Failed to get file",
                component="FileStorageService",
                operation="get_failed",
                error_type=type(e).__name__
            )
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
