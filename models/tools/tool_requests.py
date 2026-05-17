"""
Tool Request Models
===================

Models for user tool requests (the feedback flywheel).
Users request tools they need, we aggregate and build based on demand.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field
from shared_layer.model import MongoModel


class ToolRequestStatus(str, Enum):
    """Tool request status."""

    PENDING = "pending"  # New request, not reviewed
    REVIEWING = "reviewing"  # Under admin review
    APPROVED = "approved"  # Approved for implementation
    REJECTED = "rejected"  # Rejected
    IMPLEMENTED = "implemented"  # Tool has been built


class ToolRequest(MongoModel):
    """
    User request for a new tool.

    This is the feedback flywheel - users request tools,
    we aggregate similar requests, and build what's needed.

    Design Decision: Tied to business_id because:
    - Tools are business-specific (based on domain/subdomain)
    - Allows aggregation across businesses in same vertical
    - User can have multiple businesses in future
    """

    _mongo_id_field = "request_id"

    # Identity
    request_id: str = Field(..., description="Unique request ID")
    user_id: str = Field(..., description="Requesting user ID")
    business_id: str = Field(..., description="Business ID this request is for")

    # Request Details
    request_text: str = Field(..., description="What tool the user wants")
    use_case: Optional[str] = Field(None, description="How they would use it")
    frequency: Optional[str] = Field(None, description="How often: daily, weekly, monthly, occasionally")
    current_workaround: Optional[str] = Field(None, description="What they do currently without this tool")

    # Classification (added by admin during review)
    category: Optional[str] = Field(None, description="Tool category: search, analysis, generation, lookup")
    similar_to_tool: Optional[str] = Field(None, description="If similar to an existing tool")

    # Status
    status: ToolRequestStatus = Field(default=ToolRequestStatus.PENDING, description="Request status")
    admin_notes: Optional[str] = Field(None, description="Internal admin notes")
    rejection_reason: Optional[str] = Field(None, description="Why request was rejected")

    # Implementation (if approved and built)
    implemented_tool_id: Optional[str] = Field(None, description="ID of the tool that was built")
    implemented_at: Optional[datetime] = Field(None, description="When tool was implemented")

    # Aggregation (for prioritization)
    similar_requests_count: int = Field(default=1, description="How many users requested similar")
    upvotes: int = Field(default=0, description="Other users who want this")
    upvoted_by: List[str] = Field(default_factory=list, description="User IDs who upvoted")

    # Timestamps
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), description="Request creation timestamp"
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), description="Last update timestamp"
    )
    reviewed_at: Optional[datetime] = Field(None, description="When admin reviewed")
    reviewed_by: Optional[str] = Field(None, description="Admin who reviewed")

    def can_upvote(self, user_id: str) -> bool:
        """Check if user can upvote this request."""
        return user_id not in self.upvoted_by and user_id != self.user_id

    def add_upvote(self, user_id: str) -> bool:
        """Add an upvote from a user."""
        if not self.can_upvote(user_id):
            return False
        self.upvoted_by.append(user_id)
        self.upvotes += 1
        return True


class CreateToolRequestInput(BaseModel):
    """Input for creating a tool request from the owner workspace."""

    request_text: str = Field(..., min_length=10, max_length=1000, description="What tool do you need?")
    use_case: Optional[str] = Field(None, max_length=500, description="How would you use this tool?")
    frequency: Optional[str] = Field(None, description="How often: daily, weekly, monthly, occasionally")
    current_workaround: Optional[str] = Field(None, max_length=500, description="What do you do currently?")


class ToolRequestResponse(BaseModel):
    """Response model for a user tool request."""

    request_id: str
    business_id: str
    request_text: str
    use_case: Optional[str]
    frequency: Optional[str]
    current_workaround: Optional[str]
    status: str
    upvotes: int
    has_upvoted: bool
    created_at: datetime
    implemented_tool_id: Optional[str]

    @classmethod
    def from_tool_request(cls, request: ToolRequest, current_business_id: str) -> "ToolRequestResponse":
        """Create a response from the persisted ToolRequest entity."""
        return cls(
            request_id=request.request_id,
            business_id=request.business_id,
            request_text=request.request_text,
            use_case=request.use_case,
            frequency=request.frequency,
            current_workaround=request.current_workaround,
            status=request.status.value,
            upvotes=request.upvotes,
            has_upvoted=current_business_id in request.upvoted_by,
            created_at=request.created_at,
            implemented_tool_id=request.implemented_tool_id,
        )


class ToolRequestListResponse(BaseModel):
    """Paginated response for tool request lists."""

    success: bool
    requests: List[ToolRequestResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
