"""Business profile API models.

Profile DTOs are the HTTP-facing shape for reading and updating a registered
business. The persistent Mongo entity stays in models.business_profile.entities.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from models.business_profile.entities import BusinessStatus, Contact, Location, ToolConfig


class UpdateBusinessRequest(BaseModel):
    """
    Request to update business profile.

    All fields are optional - only provided fields will be updated.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_name": "Sharma Advisory Services",
                "address": "Plot 123, Road No. 36",
                "landmark": "Near Metro Station",
                "pincode": "500033",
                "website": "https://sharmaadvisory.in",
            }
        }
    )

    business_name: Optional[str] = Field(None, min_length=2, max_length=100, description="Updated business name")
    category: Optional[str] = Field(None, description="Updated category (changes available tools)")

    # Location updates
    city: Optional[str] = Field(None, description="City name")
    area: Optional[str] = Field(None, description="Area/locality")
    address: Optional[str] = Field(None, description="Full street address")
    landmark: Optional[str] = Field(None, description="Nearby landmark")
    pincode: Optional[str] = Field(None, description="Postal code")

    # Contact updates
    phone: Optional[str] = Field(None, description="Phone number")
    email: Optional[str] = Field(None, description="Business email")
    website: Optional[str] = Field(None, description="Website URL")

    # Owner updates
    owner_name: Optional[str] = Field(None, description="Owner name")
    owner_email: Optional[str] = Field(None, description="Owner email")


class BusinessResponse(BaseModel):
    """Complete business profile response."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_id": "sharma_advisory_hyd_001",
                "business_name": "Sharma Advisory Services",
                "category": "management",
                "domain": "consulting",
                "subdomain": "management",
                "location": {
                    "city": "Hyderabad",
                    "area": "Jubilee Hills",
                    "address": "Plot 123, Road No. 36",
                    "pincode": "500033",
                },
                "contact": {
                    "phone": "+919876543210",
                    "email": "contact@sharmaadvisory.in",
                    "website": "https://sharmaadvisory.in",
                },
                "owner_name": "Rahul Sharma",
                "owner_email": "rahul@sharmaadvisory.in",
                "status": "active",
                "tool_config": {"custom_tools": [], "disabled_tools": []},
                "plan": "free",
                "created_at": "2025-01-15T10:30:00Z",
                "updated_at": "2025-01-15T12:00:00Z",
                "activated_at": "2025-01-15T11:00:00Z",
            }
        }
    )

    business_id: str
    business_name: str
    category: str
    domain: str
    subdomain: str

    location: Location
    contact: Contact

    owner_name: str
    owner_email: Optional[str]

    status: BusinessStatus

    tool_config: ToolConfig

    plan: str

    created_at: datetime
    updated_at: datetime
    activated_at: Optional[datetime]
