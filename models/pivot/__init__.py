"""
Pivot Models Package
====================

New data models for the OmInsights pivot to Professional Intelligence Tools.

Collections:
- users: User accounts & subscriptions (updated)
- documents: Document metadata
- document_chunks: Chunked & embedded content
- tool_requests: User tool requests
"""

from models.pivot.user import (
    User,
    UserRole,
    UserStatus,
    Subscription,
    SubscriptionTier,
    Usage,
    Session,
    OTPCode
)

from models.pivot.document import (
    Document,
    DocumentStatus,
    DocumentMetadata,
    DocumentChunk
)

from models.pivot.tool_request import (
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
