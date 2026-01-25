"""
Tools Models Package
====================

Data models for OmInsights intelligent tools platform.

Collections:
- users: User accounts & subscriptions
- documents: Document metadata
- document_chunks: Chunked & embedded content
- tool_requests: User tool requests
"""

from models.tools.user import (
    User,
    UserRole,
    UserStatus,
    Subscription,
    SubscriptionTier,
    Usage,
    Session,
    OTPCode
)

from models.tools.document import (
    Document,
    DocumentStatus,
    DocumentMetadata,
    DocumentChunk
)

from models.tools.tool_request import (
    ToolRequest,
    ToolRequestStatus
)

__all__ = [
    # User
    "User",
    "UserRole", 
    "UserStatus",
    "Subscription",
    "SubscriptionTier",
    "Usage",
    "Session",
    "OTPCode",
    # Document
    "Document",
    "DocumentStatus",
    "DocumentMetadata",
    "DocumentChunk",
    # Tool Request
    "ToolRequest",
    "ToolRequestStatus",
]
