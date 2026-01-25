"""
Business entity model.

This is the core data model representing a business in OmInsights.
"""

from datetime import datetime
from enum import Enum
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field


class BusinessStatus(str, Enum):
    """
    Business lifecycle status.
    
    SIMPLIFIED FLOW (Jan 2026):
    - DRAFT: Brief initial state during registration
    - ACTIVE: Primary state - business can use all tools immediately
    - SUSPENDED: Admin suspended
    
    DEPRECATED (kept for backward compatibility):
    - ENRICHING, PENDING, PENDING_REVIEW, VERIFIED, LIVE
    """
    
    DRAFT = "draft"           # Initial registration (brief)
    ACTIVE = "active"         # PRIMARY STATE - business is ready to use tools
    SUSPENDED = "suspended"   # Temporarily disabled by admin
    
    # DEPRECATED - kept for backward compatibility with existing data
    ENRICHING = "enriching"   # (deprecated) AI is crawling and processing data
    PENDING = "pending"       # (deprecated) OTP verified, awaiting data review
    PENDING_REVIEW = "pending_review"  # (deprecated) AI data ready, waiting for user review
    VERIFIED = "verified"     # (deprecated) Data verified, ready to go live
    LIVE = "live"             # (deprecated) Alias for ACTIVE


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


class DataSources(BaseModel):
    """Data source tracking for a business."""
    
    website_url: Optional[str] = Field(None, description="Business website URL")
    google_business_url: Optional[str] = Field(None, description="Google Business URL")
    website_crawled: bool = Field(default=False, description="Website data crawled")
    google_maps_synced: bool = Field(default=False, description="Google Maps data synced")
    manual_entry: bool = Field(default=False, description="Manual data entry")
    last_crawl: Optional[datetime] = Field(None, description="Last crawl timestamp")
    documents: List[Dict[str, Any]] = Field(default_factory=list, description="Uploaded documents")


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
    data_sources: DataSources = Field(
        default_factory=DataSources,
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
        # Handle data_sources as dict from MongoDB
        if "data_sources" in data and isinstance(data["data_sources"], dict):
            data["data_sources"] = DataSources(**data["data_sources"])
        return cls(**data)

    def can_transition_to(self, new_status: BusinessStatus) -> bool:
        """
        Check if status transition is valid.
        
        SIMPLIFIED FLOW:
        - DRAFT → ACTIVE (normal registration)
        - ACTIVE → SUSPENDED (admin action)
        - SUSPENDED → ACTIVE (admin reactivation)
        """
        valid_transitions = {
            BusinessStatus.DRAFT: [BusinessStatus.ACTIVE, BusinessStatus.SUSPENDED],
            BusinessStatus.ACTIVE: [BusinessStatus.SUSPENDED],
            BusinessStatus.SUSPENDED: [BusinessStatus.ACTIVE, BusinessStatus.DRAFT],
            # Legacy transitions (for backward compatibility)
            BusinessStatus.PENDING: [BusinessStatus.ACTIVE, BusinessStatus.VERIFIED, BusinessStatus.SUSPENDED],
            BusinessStatus.VERIFIED: [BusinessStatus.ACTIVE, BusinessStatus.LIVE, BusinessStatus.SUSPENDED],
            BusinessStatus.LIVE: [BusinessStatus.ACTIVE, BusinessStatus.SUSPENDED],
            BusinessStatus.ENRICHING: [BusinessStatus.ACTIVE, BusinessStatus.PENDING_REVIEW, BusinessStatus.SUSPENDED],
            BusinessStatus.PENDING_REVIEW: [BusinessStatus.ACTIVE, BusinessStatus.VERIFIED, BusinessStatus.SUSPENDED],
        }
        return new_status in valid_transitions.get(self.status, [])
