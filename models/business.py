"""
Business entity model.

This is the core data model representing a business in OmInsights.
"""

from datetime import datetime
from enum import Enum
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field


class BusinessStatus(str, Enum):
    """Business lifecycle status."""
    
    DRAFT = "draft"           # Initial registration, data incomplete
    PENDING = "pending"       # OTP verified, awaiting data review
    VERIFIED = "verified"     # Data verified, ready to go live
    LIVE = "live"             # Active and serving customers
    SUSPENDED = "suspended"   # Temporarily disabled


class Location(BaseModel):
    """Business location details."""
    
    city: str = Field(..., description="City name")
    area: str = Field(..., description="Area/locality name")
    address: Optional[str] = Field(None, description="Full street address")
    landmark: Optional[str] = Field(None, description="Nearby landmark")
    pincode: Optional[str] = Field(None, description="Postal code")
    state: Optional[str] = Field(None, description="State name")
    coordinates: Optional[Dict[str, float]] = Field(
        None, description="Lat/lng coordinates"
    )
    google_maps_url: Optional[str] = Field(None, description="Google Maps URL")


class Contact(BaseModel):
    """Business contact information."""
    
    phone: str = Field(..., description="Primary phone number")
    whatsapp: str = Field(..., description="WhatsApp number for customers")
    email: Optional[str] = Field(None, description="Business email")
    website: Optional[str] = Field(None, description="Website URL")


class ToolConfig(BaseModel):
    """Tool configuration for a business."""
    
    custom_tools: List[str] = Field(
        default_factory=list,
        description="Additional tools enabled for this business"
    )
    disabled_tools: List[str] = Field(
        default_factory=list,
        description="Tools disabled for this business"
    )


class Business(BaseModel):
    """
    Core business entity.
    
    This model represents a business registered on OmInsights platform.
    It contains all the information needed for the AI assistant to
    answer customer queries.
    """
    
    # Identity
    business_id: str = Field(..., description="Unique business identifier")
    business_name: str = Field(..., description="Display name of the business")
    
    # Classification (for MCP tool filtering)
    domain: str = Field(..., description="Business domain (e.g., food_beverage)")
    subdomain: str = Field(..., description="Business subdomain (e.g., cafe)")
    category: str = Field(..., description="User-friendly category (e.g., Cafe)")
    
    # Location & Contact
    location: Location = Field(..., description="Business location")
    contact: Contact = Field(..., description="Contact information")
    
    # Owner Information
    owner_name: str = Field(..., description="Business owner name")
    owner_phone: str = Field(..., description="Owner's phone number")
    owner_email: Optional[str] = Field(None, description="Owner's email")
    
    # Tool Configuration
    tool_config: ToolConfig = Field(
        default_factory=ToolConfig,
        description="Tool enablement configuration"
    )
    
    # Status & Lifecycle
    status: BusinessStatus = Field(
        default=BusinessStatus.DRAFT,
        description="Current business status"
    )
    
    # Verification
    whatsapp_verified: bool = Field(
        default=False,
        description="Whether WhatsApp number is verified"
    )
    
    # Data Sources (for tracking where data came from)
    data_sources: Dict[str, bool] = Field(
        default_factory=lambda: {
            "website_crawled": False,
            "google_maps_synced": False,
            "manual_entry": False,
        },
        description="Data source tracking"
    )
    
    # Subscription (future use)
    plan: str = Field(default="starter", description="Subscription plan")
    plan_expires_at: Optional[datetime] = Field(None, description="Plan expiry date")
    
    # Metadata
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Creation timestamp"
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Last update timestamp"
    )
    activated_at: Optional[datetime] = Field(
        None,
        description="When business went live"
    )
    
    # Soft delete
    is_active: bool = Field(default=True, description="Soft delete flag")
    deleted_at: Optional[datetime] = Field(None, description="Deletion timestamp")

    def to_mongo_dict(self) -> Dict[str, Any]:
        """Convert to MongoDB document format."""
        data = self.model_dump()
        data["_id"] = self.business_id
        return data

    @classmethod
    def from_mongo_dict(cls, data: Dict[str, Any]) -> "Business":
        """Create from MongoDB document."""
        if "_id" in data:
            data["business_id"] = data.pop("_id")
        return cls(**data)

    def can_transition_to(self, new_status: BusinessStatus) -> bool:
        """Check if status transition is valid."""
        valid_transitions = {
            BusinessStatus.DRAFT: [BusinessStatus.PENDING, BusinessStatus.SUSPENDED],
            BusinessStatus.PENDING: [BusinessStatus.VERIFIED, BusinessStatus.SUSPENDED],
            BusinessStatus.VERIFIED: [BusinessStatus.LIVE, BusinessStatus.SUSPENDED],
            BusinessStatus.LIVE: [BusinessStatus.SUSPENDED],
            BusinessStatus.SUSPENDED: [BusinessStatus.DRAFT, BusinessStatus.PENDING, 
                                       BusinessStatus.VERIFIED, BusinessStatus.LIVE],
        }
        return new_status in valid_transitions.get(self.status, [])
