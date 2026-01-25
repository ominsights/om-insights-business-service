"""
Document Models
===============

Models for document upload, processing, and chunking.
Used for business document management and RAG queries.
"""

from datetime import datetime
from enum import Enum
from typing import Optional, Dict, Any, List

from pydantic import BaseModel, Field


class DocumentStatus(str, Enum):
    """Document processing status."""
    PENDING = "pending"          # Uploaded, waiting for processing
    PROCESSING = "processing"    # Currently being processed
    COMPLETED = "completed"      # Successfully processed
    FAILED = "failed"            # Processing failed


class DocumentMetadata(BaseModel):
    """Extracted document metadata."""
    
    title: Optional[str] = Field(None, description="Document title if found")
    page_count: Optional[int] = Field(None, description="Number of pages")
    word_count: Optional[int] = Field(None, description="Word count")
    language: str = Field(default="en", description="Detected language")
    
    extracted_entities: List[str] = Field(
        default_factory=list,
        description="Named entities found in document"
    )
    document_type: Optional[str] = Field(
        None,
        description="Detected type: menu, price_list, policy, etc."
    )
    date_mentioned: Optional[str] = Field(
        None,
        description="Primary date mentioned in document"
    )


class Document(BaseModel):
    """
    Document metadata entity.
    
    Stores metadata about uploaded documents.
    Actual content is in S3, chunks are in document_chunks collection.
    """
    
    # Identity
    document_id: str = Field(..., description="Unique document ID")
    user_id: str = Field(..., description="Owner user ID")
    business_id: Optional[str] = Field(None, description="Associated business ID")
    
    # File Info
    filename: str = Field(..., description="Stored filename")
    original_filename: str = Field(..., description="Original upload filename")
    mime_type: str = Field(..., description="MIME type")
    size_bytes: int = Field(..., description="File size in bytes")
    
    # Storage
    s3_key: str = Field(..., description="S3 object key")
    s3_bucket: str = Field(
        default="ominsights-documents",
        description="S3 bucket name"
    )
    
    # Processing
    processing_status: DocumentStatus = Field(
        default=DocumentStatus.PENDING,
        description="Processing status"
    )
    processing_error: Optional[str] = Field(
        None,
        description="Error message if processing failed"
    )
    chunks_count: int = Field(
        default=0,
        description="Number of chunks created"
    )
    
    # Metadata (extracted during processing)
    metadata: DocumentMetadata = Field(
        default_factory=DocumentMetadata,
        description="Extracted metadata"
    )
    
    # User Organization
    tags: List[str] = Field(
        default_factory=list,
        description="User-provided tags"
    )
    folder: Optional[str] = Field(
        None,
        description="User folder for organization"
    )
    
    # Timestamps
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Upload timestamp"
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Last update timestamp"
    )
    processed_at: Optional[datetime] = Field(
        None,
        description="When processing completed"
    )

    def to_mongo_dict(self) -> Dict[str, Any]:
        """Convert to MongoDB document format."""
        data = self.model_dump()
        data["_id"] = self.document_id
        return data

    @classmethod
    def from_mongo_dict(cls, data: Dict[str, Any]) -> "Document":
        """Create from MongoDB document."""
        if "_id" in data:
            data["document_id"] = data.pop("_id")
        return cls(**data)
    
    @property
    def size_mb(self) -> float:
        """Get file size in MB."""
        return self.size_bytes / (1024 * 1024)
    
    def is_processed(self) -> bool:
        """Check if document is fully processed."""
        return self.processing_status == DocumentStatus.COMPLETED


class DocumentChunk(BaseModel):
    """
    Document chunk with embedding.
    
    Documents are split into chunks for RAG.
    Each chunk has its text content and embedding vector.
    """
    
    # Identity
    chunk_id: str = Field(..., description="Unique chunk ID")
    document_id: str = Field(..., description="Parent document ID")
    user_id: str = Field(..., description="Owner user ID (denormalized)")
    business_id: Optional[str] = Field(None, description="Business ID (denormalized)")
    
    # Chunk Content
    chunk_index: int = Field(..., description="Order in document")
    content: str = Field(..., description="Chunk text content")
    content_length: int = Field(..., description="Character count")
    
    # Source Location
    page_number: Optional[int] = Field(None, description="Page number if from PDF")
    start_char: int = Field(..., description="Start character position")
    end_char: int = Field(..., description="End character position")
    
    # Embedding
    embedding: List[float] = Field(
        default_factory=list,
        description="Vector embedding"
    )
    embedding_model: str = Field(
        default="amazon.titan-embed-text-v2:0",
        description="Model used for embedding"
    )
    
    # Metadata (denormalized from document)
    document_filename: str = Field(..., description="Parent document filename")
    document_type: Optional[str] = Field(None, description="Document type")
    
    # Timestamp
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Chunk creation timestamp"
    )

    def to_mongo_dict(self) -> Dict[str, Any]:
        """Convert to MongoDB document format."""
        data = self.model_dump()
        data["_id"] = self.chunk_id
        return data

    @classmethod
    def from_mongo_dict(cls, data: Dict[str, Any]) -> "DocumentChunk":
        """Create from MongoDB document."""
        if "_id" in data:
            data["chunk_id"] = data.pop("_id")
        return cls(**data)
