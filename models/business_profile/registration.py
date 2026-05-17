"""Business registration API models.

This file owns only the initial owner-facing business registration contract.
Keeping it separate from profile and admin DTOs makes registration changes easy
to review without scanning unrelated API models.
"""

import re
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from models.business_profile.entities import BusinessStatus


class RegisterBusinessRequest(BaseModel):
    """
    Request to register a new business.

    SIMPLIFIED FLOW (Jan 2026):
    - Business is set to ACTIVE immediately after registration
    - User gets immediate access to Query Interface + Tools
    - Website URL is optional
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_name": "Sharma Advisory Services",
                "domain": "consulting",
                "subdomain": "management",
                "category": "management",
                "city": "Hyderabad",
                "area": "Jubilee Hills",
                "address": "Plot 123, Road No. 36",
                "phone": "+919876543210",
                "owner_name": "Rahul Sharma",
                "email": "contact@sharmaadvisory.in",
                "website_url": "https://sharmaadvisory.in",
            }
        }
    )

    business_name: str = Field(
        ...,
        min_length=2,
        max_length=100,
        description="Name of the business as it should appear to customers",
        examples=["Sharma Advisory Services", "Patel Tax Advisors", "TechConsult"],
    )
    domain: str = Field(
        ...,
        description="Business domain for tool loading (e.g., legal, ca, consulting)",
        examples=["legal", "ca", "consulting"],
    )
    subdomain: str = Field(
        ...,
        description=(
            "Business specialization. Legal: general, litigation, corporate, tax_advisory. "
            "CA: general, audit, tax, advisory. Consulting: general, management, technology."
        ),
        examples=["general", "litigation", "corporate", "audit", "tax", "advisory"],
    )
    category: Optional[str] = Field(
        None,
        description="Deprecated legacy category alias. New clients should send domain/subdomain only.",
        examples=["general", "litigation", "corporate", "audit"],
    )
    city: str = Field(
        ...,
        min_length=2,
        description="City where the business is located",
        examples=["Hyderabad", "Mumbai", "Bangalore"],
    )
    area: str = Field(
        ...,
        min_length=2,
        description="Area/locality within the city",
        examples=["Jubilee Hills", "Bandra West", "Koramangala"],
    )
    address: Optional[str] = Field(
        None, description="Full street address", examples=["Plot 123, Road No. 36, Jubilee Hills"]
    )
    phone: str = Field(
        ...,
        description="Business phone number. " "Must include country code (e.g., +91 for India)",
        examples=["+919876543210", "+918765432109"],
    )

    # Optional fields
    owner_name: str = Field(
        ..., min_length=2, description="Full name of the business owner", examples=["Rahul Sharma", "Priya Patel"]
    )
    owner_email: Optional[str] = Field(
        None, description="Owner's email address for account notifications", examples=["owner@business.com"]
    )
    email: Optional[str] = Field(
        None, description="Business email (alias for owner_email)", examples=["info@business.com"]
    )

    # Data Sources (Optional - for future use)
    website_url: Optional[str] = Field(
        None,
        description="Business website URL (optional)",
        examples=["https://mybusiness.com", "https://drunkenmonkey.in"],
    )
    google_business_url: Optional[str] = Field(
        None,
        description="Google Business URL (optional)",
        examples=["https://google.com/search?q=my+business", "https://maps.google.com/?cid=123456789"],
    )

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        """Validate and normalize phone number."""
        # Remove spaces, dashes, etc.
        cleaned = re.sub(r"[\s\-\(\)]", "", v)

        # Ensure it starts with + or add +91 for Indian numbers
        if not cleaned.startswith("+"):
            if cleaned.startswith("91") and len(cleaned) == 12:
                cleaned = "+" + cleaned
            elif len(cleaned) == 10:
                cleaned = "+91" + cleaned
            else:
                raise ValueError("Invalid phone number format")

        # Validate format
        if not re.match(r"^\+\d{10,15}$", cleaned):
            raise ValueError("Phone number must be 10-15 digits with country code")

        return cleaned


class RegisterBusinessResponse(BaseModel):
    """
    Response after business registration.

    SIMPLIFIED FLOW (Jan 2026):
    - Business is set to ACTIVE immediately
    - User gets immediate access to Query Interface + Tools
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_id": "sharma_advisory_hyd_001",
                "status": "active",
                "next_step": "dashboard",
                "message": "Welcome! Your business is ready. Start using AI tools now.",
            }
        }
    )

    business_id: str = Field(
        ...,
        description="Generated unique business ID (format: name_city_sequence)",
        examples=["sharma_advisory_hyd_001"],
    )
    status: BusinessStatus = Field(..., description="Business status (always 'active' in simplified flow)")
    next_step: str = Field(..., description="Next step (always 'dashboard' in simplified flow)", examples=["dashboard"])
    otp_sent_to: Optional[str] = Field(None, description="(deprecated - unused)")
    message: str = Field(..., description="User-friendly welcome message")
