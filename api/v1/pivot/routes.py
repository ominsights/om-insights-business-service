"""
Pivot API Routes
================

New endpoints for Professional Intelligence Tools pivot.

Endpoints:
- /v1/pivot/documents - Document management
- /v1/pivot/tools - Tool catalog
- /v1/pivot/query - Query endpoint (calls Context Engine)
- /v1/pivot/usage - Usage tracking

Design Decisions:
- User-based (not business-based) - users are professionals
- Tier-based access control (free/pro/enterprise)
- Clean separation: Business Service = data, Context Engine = intelligence
"""

import sys
sys.path.insert(0, '..')

import uuid
from datetime import datetime
from typing import Optional, List

from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Query
from pydantic import BaseModel, Field

from api.v1.auth.dependencies import get_current_user
from shared_layer.logging import StructuredLogger
from shared_layer.exceptions import api_handler

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/pivot", tags=["pivot"])


# ═══════════════════════════════════════════════════════════════════════════════
# REQUEST/RESPONSE MODELS
# ═══════════════════════════════════════════════════════════════════════════════

class DocumentUploadResponse(BaseModel):
    """Response for document upload."""
    success: bool
    document_id: str
    filename: str
    size_bytes: int
    processing_status: str
    message: str


class DocumentResponse(BaseModel):
    """Document metadata response."""
    document_id: str
    filename: str
    original_filename: str
    mime_type: str
    size_bytes: int
    processing_status: str
    chunks_count: int
    tags: List[str]
    folder: Optional[str]
    created_at: datetime
    processed_at: Optional[datetime]


class DocumentListResponse(BaseModel):
    """List of documents response."""
    success: bool
    documents: List[DocumentResponse]
    total: int
    page: int
    page_size: int


class ToolResponse(BaseModel):
    """Tool information response."""
    tool_id: str
    name: str
    slug: str
    description: str
    short_description: str
    category: str
    tier: str
    icon: str
    is_featured: bool
    available: bool  # Based on user's tier


class ToolCatalogResponse(BaseModel):
    """Tool catalog response."""
    success: bool
    tools: List[ToolResponse]
    user_tier: str
    total_available: int
    total_locked: int


class UsageResponse(BaseModel):
    """User usage response."""
    success: bool
    queries_this_month: int
    queries_limit: int
    queries_remaining: int
    storage_used_mb: float
    storage_limit_mb: float
    storage_remaining_mb: float
    documents_count: int
    subscription_tier: str
    subscription_expires_at: Optional[datetime]


class UpdateTagsRequest(BaseModel):
    """Request to update document tags."""
    tags: List[str] = Field(..., description="New tags for the document")
    folder: Optional[str] = Field(None, description="Folder to move document to")


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload document",
    description="Upload a document for processing. Supports PDF, DOCX, TXT.",
)
@api_handler()
async def upload_document(
    file: UploadFile = File(...),
    tags: Optional[str] = Query(None, description="Comma-separated tags"),
    folder: Optional[str] = Query(None, description="Folder name"),
    current_user: dict = Depends(get_current_user),
):
    """
    Upload a document for processing.
    
    The document will be:
    1. Stored in S3
    2. Queued for processing (text extraction, chunking, embedding)
    3. Available for querying once processed
    
    Supported formats: PDF, DOCX, TXT
    Max size: 50MB (free), 100MB (pro)
    """
    user_id = current_user["sub"]
    user_tier = current_user.get("tier", "free")
    
    # Validate file type
    allowed_types = ["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", 
                     "text/plain"]
    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_FILE_TYPE",
                "message": f"File type {file.content_type} not supported. Use PDF, DOCX, or TXT."
            }
        )
    
    # Check file size
    max_size_mb = 100 if user_tier in ["pro", "enterprise"] else 50
    content = await file.read()
    size_bytes = len(content)
    size_mb = size_bytes / (1024 * 1024)
    
    if size_mb > max_size_mb:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "FILE_TOO_LARGE",
                "message": f"File size {size_mb:.1f}MB exceeds limit of {max_size_mb}MB"
            }
        )
    
    # TODO: Check storage quota
    # TODO: Upload to S3
    # TODO: Create document record in MongoDB
    # TODO: Queue for processing
    # TODO: Invalidate query cache for user
    
    document_id = f"doc_{uuid.uuid4().hex[:12]}"
    tag_list = [t.strip() for t in tags.split(",")] if tags else []
    
    logger.info(
        "Document uploaded",
        extra={
            "user_id": user_id,
            "document_id": document_id,
            "filename": file.filename,
            "size_bytes": size_bytes,
            "mime_type": file.content_type
        }
    )
    
    return DocumentUploadResponse(
        success=True,
        document_id=document_id,
        filename=file.filename,
        size_bytes=size_bytes,
        processing_status="pending",
        message="Document uploaded successfully. Processing will begin shortly."
    )


@router.get(
    "/documents",
    response_model=DocumentListResponse,
    summary="List documents",
    description="List all documents for the current user.",
)
@api_handler()
async def list_documents(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    folder: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """List user's documents with pagination and filters."""
    user_id = current_user["sub"]
    
    # TODO: Query MongoDB for user's documents
    # TODO: Apply filters (folder, status, search)
    # TODO: Paginate results
    
    # Placeholder response
    return DocumentListResponse(
        success=True,
        documents=[],
        total=0,
        page=page,
        page_size=page_size
    )


@router.get(
    "/documents/{document_id}",
    response_model=DocumentResponse,
    summary="Get document",
    description="Get document metadata by ID.",
)
@api_handler()
async def get_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Get document metadata."""
    user_id = current_user["sub"]
    
    # TODO: Query MongoDB for document
    # TODO: Verify ownership
    
    raise HTTPException(
        status_code=404,
        detail={
            "code": "DOCUMENT_NOT_FOUND",
            "message": f"Document {document_id} not found"
        }
    )


@router.put(
    "/documents/{document_id}/tags",
    summary="Update document tags",
    description="Update tags and folder for a document.",
)
@api_handler()
async def update_document_tags(
    document_id: str,
    request: UpdateTagsRequest,
    current_user: dict = Depends(get_current_user),
):
    """Update document tags and folder."""
    user_id = current_user["sub"]
    
    # TODO: Update document in MongoDB
    # TODO: Verify ownership
    
    return {
        "success": True,
        "message": "Document updated",
        "data": {
            "document_id": document_id,
            "tags": request.tags,
            "folder": request.folder
        }
    }


@router.delete(
    "/documents/{document_id}",
    summary="Delete document",
    description="Delete a document and all its chunks.",
)
@api_handler()
async def delete_document(
    document_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Delete a document.
    
    This will:
    1. Delete document from S3
    2. Delete document record from MongoDB
    3. Delete all chunks from MongoDB
    4. Invalidate query cache for user
    """
    user_id = current_user["sub"]
    
    # TODO: Verify ownership
    # TODO: Delete from S3
    # TODO: Delete from MongoDB (document + chunks)
    # TODO: Invalidate query cache
    
    logger.info(
        "Document deleted",
        extra={"user_id": user_id, "document_id": document_id}
    )
    
    return {
        "success": True,
        "message": "Document deleted",
        "data": {"document_id": document_id}
    }


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CATALOG
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/tools",
    response_model=ToolCatalogResponse,
    summary="Get tool catalog",
    description="Get all available tools based on user's subscription tier.",
)
@api_handler()
async def get_tool_catalog(
    category: Optional[str] = Query(None, description="Filter by category"),
    current_user: dict = Depends(get_current_user),
):
    """
    Get tool catalog.
    
    Returns all tools with availability based on user's tier:
    - Free tier: Only free tools available
    - Pro tier: Free + Pro tools available
    - Enterprise: All tools available
    
    Tools are loaded from MongoDB (Tools as Data pattern).
    """
    user_id = current_user["sub"]
    user_tier = current_user.get("tier", "free")
    user_vertical = current_user.get("vertical", "all")
    
    # TODO: Query MongoDB for tools
    # TODO: Filter by vertical and category
    # TODO: Mark availability based on tier
    
    # Placeholder with MVP tools
    tools = [
        ToolResponse(
            tool_id="tool_document_search",
            name="Document Search",
            slug="document_search",
            description="Search across all your uploaded documents using natural language",
            short_description="Search your documents",
            category="search",
            tier="free",
            icon="search",
            is_featured=True,
            available=True
        ),
        ToolResponse(
            tool_id="tool_document_summary",
            name="Document Summary",
            slug="document_summary",
            description="Generate concise summaries of your documents",
            short_description="Summarize documents",
            category="analysis",
            tier="free",
            icon="file-text",
            is_featured=True,
            available=True
        ),
        ToolResponse(
            tool_id="tool_precedent_finder",
            name="Precedent Finder",
            slug="precedent_finder",
            description="Find relevant legal precedents and case law",
            short_description="Find precedents",
            category="search",
            tier="pro",
            icon="scale",
            is_featured=True,
            available=user_tier in ["pro", "enterprise"]
        ),
        ToolResponse(
            tool_id="tool_contract_analyzer",
            name="Contract Analyzer",
            slug="contract_analyzer",
            description="Analyze contracts for key clauses, risks, and obligations",
            short_description="Analyze contracts",
            category="analysis",
            tier="pro",
            icon="file-check",
            is_featured=True,
            available=user_tier in ["pro", "enterprise"]
        ),
    ]
    
    # Filter by category if provided
    if category:
        tools = [t for t in tools if t.category == category]
    
    available_count = sum(1 for t in tools if t.available)
    locked_count = len(tools) - available_count
    
    return ToolCatalogResponse(
        success=True,
        tools=tools,
        user_tier=user_tier,
        total_available=available_count,
        total_locked=locked_count
    )


@router.get(
    "/tools/{tool_slug}",
    summary="Get tool details",
    description="Get detailed information about a specific tool.",
)
@api_handler()
async def get_tool_details(
    tool_slug: str,
    current_user: dict = Depends(get_current_user),
):
    """Get detailed tool information including input/output schema."""
    user_id = current_user["sub"]
    user_tier = current_user.get("tier", "free")
    
    # TODO: Query MongoDB for tool by slug
    # TODO: Include input_schema and output_schema
    
    raise HTTPException(
        status_code=404,
        detail={
            "code": "TOOL_NOT_FOUND",
            "message": f"Tool {tool_slug} not found"
        }
    )


# ═══════════════════════════════════════════════════════════════════════════════
# USAGE TRACKING
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/usage",
    response_model=UsageResponse,
    summary="Get usage",
    description="Get current usage and limits for the user.",
)
@api_handler()
async def get_usage(
    current_user: dict = Depends(get_current_user),
):
    """
    Get user's current usage and limits.
    
    Returns:
    - Queries used this month vs limit
    - Storage used vs limit
    - Document count
    - Subscription info
    """
    user_id = current_user["sub"]
    user_tier = current_user.get("tier", "free")
    
    # TODO: Query MongoDB for user's usage
    
    # Tier limits
    limits = {
        "free": {"queries": 50, "storage_mb": 500},
        "pro": {"queries": -1, "storage_mb": 10240},  # -1 = unlimited
        "enterprise": {"queries": -1, "storage_mb": 102400}
    }
    
    tier_limits = limits.get(user_tier, limits["free"])
    queries_limit = tier_limits["queries"]
    storage_limit = tier_limits["storage_mb"]
    
    # Placeholder values
    queries_used = 0
    storage_used = 0.0
    documents_count = 0
    
    queries_remaining = -1 if queries_limit == -1 else max(0, queries_limit - queries_used)
    storage_remaining = max(0, storage_limit - storage_used)
    
    return UsageResponse(
        success=True,
        queries_this_month=queries_used,
        queries_limit=queries_limit,
        queries_remaining=queries_remaining,
        storage_used_mb=storage_used,
        storage_limit_mb=storage_limit,
        storage_remaining_mb=storage_remaining,
        documents_count=documents_count,
        subscription_tier=user_tier,
        subscription_expires_at=None
    )


# ═══════════════════════════════════════════════════════════════════════════════
# FOLDERS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/folders",
    summary="List folders",
    description="List all folders for the current user.",
)
@api_handler()
async def list_folders(
    current_user: dict = Depends(get_current_user),
):
    """List user's document folders."""
    user_id = current_user["sub"]
    
    # TODO: Query MongoDB for distinct folders
    
    return {
        "success": True,
        "folders": [],
        "total": 0
    }


# ═══════════════════════════════════════════════════════════════════════════════
# CACHE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/cache/invalidate",
    summary="Invalidate cache",
    description="Invalidate query cache for the current user.",
)
@api_handler()
async def invalidate_cache(
    current_user: dict = Depends(get_current_user),
):
    """
    Manually invalidate query cache.
    
    This is automatically done on document upload/delete,
    but can be triggered manually if needed.
    """
    user_id = current_user["sub"]
    
    # TODO: Call Context Engine to invalidate cache
    # This would be an HTTP call to Context Engine's cache invalidation endpoint
    
    logger.info(
        "Cache invalidated manually",
        extra={"user_id": user_id}
    )
    
    return {
        "success": True,
        "message": "Cache invalidated",
        "data": {"user_id": user_id}
    }
