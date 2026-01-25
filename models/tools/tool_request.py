"""
Tool Request Models
===================

Models for user tool requests (the feedback flywheel).
Users request tools they need, we aggregate and build based on demand.
"""

from datetime import datetime
from enum import Enum
from typing import Optional, Dict, Any, List

from pydantic import BaseModel, Field


class ToolRequestStatus(str, Enum):
    """Tool request status."""
    PENDING = "pending"          # New request, not reviewed
    REVIEWING = "reviewing"      # Under admin review
    APPROVED = "approved"        # Approved for implementation
    REJECTED = "rejected"        # Rejected
    IMPLEMENTED = "implemented"  # Tool has been built


class ToolRequest(BaseModel):
    """
    User request for a new tool.
    
    This is the feedback flywheel - users request tools,
    we aggregate similar requests, and build what's needed.
    
    Design Decision: Tied to business_id because:
    - Tools are business-specific (based on domain/subdomain)
    - Allows aggregation across businesses in same vertical
    - User can have multiple businesses in future
    """
    
    # Identity
    request_id: str = Field(..., description="Unique request ID")
    user_id: str = Field(..., description="Requesting user ID")
    business_id: str = Field(..., description="Business ID this request is for")
    
    # Request Details
    request_text: str = Field(
        ...,
        description="What tool the user wants"
    )
    use_case: Optional[str] = Field(
        None,
        description="How they would use it"
    )
    frequency: Optional[str] = Field(
        None,
        description="How often: daily, weekly, monthly, occasionally"
    )
    current_workaround: Optional[str] = Field(
        None,
        description="What they do currently without this tool"
    )
    
    # Classification (added by admin during review)
    category: Optional[str] = Field(
        None,
        description="Tool category: search, analysis, generation, lookup"
    )
    similar_to_tool: Optional[str] = Field(
        None,
        description="If similar to an existing tool"
    )
    
    # Status
    status: ToolRequestStatus = Field(
        default=ToolRequestStatus.PENDING,
        description="Request status"
    )
    admin_notes: Optional[str] = Field(
        None,
        description="Internal admin notes"
    )
    rejection_reason: Optional[str] = Field(
        None,
        description="Why request was rejected"
    )
    
    # Implementation (if approved and built)
    implemented_tool_id: Optional[str] = Field(
        None,
        description="ID of the tool that was built"
    )
    implemented_at: Optional[datetime] = Field(
        None,
        description="When tool was implemented"
    )
    
    # Aggregation (for prioritization)
    similar_requests_count: int = Field(
        default=1,
        description="How many users requested similar"
    )
    upvotes: int = Field(
        default=0,
        description="Other users who want this"
    )
    upvoted_by: List[str] = Field(
        default_factory=list,
        description="User IDs who upvoted"
    )
    
    # Timestamps
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Request creation timestamp"
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Last update timestamp"
    )
    reviewed_at: Optional[datetime] = Field(
        None,
        description="When admin reviewed"
    )
    reviewed_by: Optional[str] = Field(
        None,
        description="Admin who reviewed"
    )

    def to_mongo_dict(self) -> Dict[str, Any]:
        """Convert to MongoDB document format."""
        data = self.model_dump()
        data["_id"] = self.request_id
        return data

    @classmethod
    def from_mongo_dict(cls, data: Dict[str, Any]) -> "ToolRequest":
        """Create from MongoDB document."""
        if "_id" in data:
            data["request_id"] = data.pop("_id")
        return cls(**data)
    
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
