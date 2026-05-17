"""
Business entity model.

This is the core data model representing a business in OmInsights.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator
from shared_layer.model import MongoModel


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

    DRAFT = "draft"  # Initial registration (brief)
    ACTIVE = "active"  # PRIMARY STATE - business is ready to use tools
    SUSPENDED = "suspended"  # Temporarily disabled by admin

    # DEPRECATED - kept for backward compatibility with existing data
    ENRICHING = "enriching"  # (deprecated) AI is crawling and processing data
    PENDING = "pending"  # (deprecated) OTP verified, awaiting data review
    PENDING_REVIEW = "pending_review"  # (deprecated) AI data ready, waiting for user review
    VERIFIED = "verified"  # (deprecated) Data verified, ready to go live
    LIVE = "live"  # (deprecated) Alias for ACTIVE


class Location(BaseModel):
    """Business location details."""

    city: str = Field(..., description="City name")
    area: str = Field(..., description="Area/locality name")
    address: Optional[str] = Field(None, description="Full street address")
    landmark: Optional[str] = Field(None, description="Nearby landmark")
    pincode: Optional[str] = Field(None, description="Postal code")
    state: Optional[str] = Field(None, description="State name")
    coordinates: Optional[Dict[str, float]] = Field(None, description="Lat/lng coordinates")
    google_maps_url: Optional[str] = Field(None, description="Google Maps URL")


class Contact(BaseModel):
    """Business contact information."""

    phone: str = Field(default="", description="Primary phone number")
    email: Optional[str] = Field(None, description="Business email")
    website: Optional[str] = Field(None, description="Website URL")

    @model_validator(mode="before")
    @classmethod
    def migrate_whatsapp_to_phone(cls, data: Any) -> Any:
        """Handle old MongoDB docs that have 'whatsapp' instead of 'phone'."""
        if isinstance(data, dict):
            if not data.get("phone") and data.get("whatsapp"):
                data["phone"] = data.pop("whatsapp")
            elif "whatsapp" in data:
                data.pop("whatsapp", None)
        return data


class ToolConfig(BaseModel):
    """Tool configuration for a business."""

    custom_tools: List[str] = Field(default_factory=list, description="Additional tools enabled for this business")
    disabled_tools: List[str] = Field(default_factory=list, description="Tools disabled for this business")


class DataSources(BaseModel):
    """Legacy source URL hints kept for backward-compatible business documents.

    The retired enrichment/crawling product used to track crawl/sync/manual flags
    here. New product code must not write those flags; document and vertical state
    now live in their owning collections.
    """

    website_url: Optional[str] = Field(None, description="Business website URL")
    google_business_url: Optional[str] = Field(None, description="Google Business URL")


class Business(MongoModel):
    """
    Core business entity.

    This model represents a business registered on OmInsights platform.
    It contains all the information needed for the AI assistant to
    answer customer queries.
    """

    _mongo_id_field = "business_id"

    # Identity
    business_id: str = Field(..., description="Unique business identifier")
    business_name: str = Field(..., description="Display name of the business")

    # Classification (for MCP tool filtering)
    domain: str = Field(..., description="Business domain (e.g., legal, ca, consulting)")
    subdomain: str = Field(..., description="Business subdomain (e.g., litigation, audit, management)")
    category: str = Field(..., description="User-friendly category (e.g., Litigation)")

    # Location & Contact
    location: Location = Field(..., description="Business location")
    contact: Contact = Field(..., description="Contact information")

    # Owner Information
    owner_name: str = Field(..., description="Business owner name")
    owner_phone: str = Field(default="", description="Owner's phone number")
    owner_email: Optional[str] = Field(None, description="Owner's email")

    # Tool Configuration
    tool_config: ToolConfig = Field(default_factory=ToolConfig, description="Tool enablement configuration")

    # Status & Lifecycle
    status: BusinessStatus = Field(default=BusinessStatus.DRAFT, description="Current business status")

    # Data Sources (for tracking where data came from)
    data_sources: DataSources = Field(default_factory=DataSources, description="Data source tracking")

    # Subscription (legacy fallback; use EntitlementService.resolve_effective_plan() as authoritative plan)
    plan: str = Field(default="starter", description="Subscription plan")
    plan_expires_at: Optional[datetime] = Field(None, description="Plan expiry date")

    # Metadata
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), description="Creation timestamp")
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc), description="Last update timestamp"
    )
    activated_at: Optional[datetime] = Field(None, description="When business went live")

    # Soft delete
    is_active: bool = Field(default=True, description="Soft delete flag")
    deleted_at: Optional[datetime] = Field(None, description="Deletion timestamp")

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
