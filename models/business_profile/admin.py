"""Platform-admin business response models.

These DTOs support internal admin and support views. They are deliberately kept
out of owner-facing profile modules so admin-only shape changes are obvious.
"""

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from models.business_profile.entities import BusinessStatus


class BusinessListItem(BaseModel):
    """Simplified business info for list view."""

    business_id: str
    business_name: str
    category: str
    domain: str
    subdomain: str
    city: str
    area: str
    phone: str
    status: BusinessStatus
    created_at: datetime


class ListBusinessesResponse(BaseModel):
    """Response for business list endpoint."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "items": [
                    {
                        "business_id": "sharma_advisory_hyd_001",
                        "business_name": "Sharma Advisory Services",
                        "category": "management",
                        "domain": "consulting",
                        "subdomain": "management",
                        "city": "Hyderabad",
                        "area": "Jubilee Hills",
                        "phone": "+919876543210",
                        "status": "active",
                        "created_at": "2025-01-01T10:00:00Z",
                    }
                ],
                "total": 100,
                "page": 1,
                "page_size": 10,
                "total_pages": 10,
            }
        }
    )

    items: List[BusinessListItem]
    total: int = Field(..., description="Total number of businesses matching filters")
    page: int = Field(..., description="Current page number")
    page_size: int = Field(..., description="Items per page")
    total_pages: int = Field(..., description="Total number of pages")


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS STATISTICS
# ═══════════════════════════════════════════════════════════════════════════════


class BusinessStatsResponse(BaseModel):
    """Response for business statistics endpoint."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "total_businesses": 24,
                "by_status": {"draft": 2, "pending": 3, "verified": 5, "live": 18, "suspended": 1},
                "by_domain": {"consulting": 12, "ca": 7, "legal": 5},
                "recent_registrations": {"today": 2, "this_week": 8, "this_month": 15},
            }
        }
    )

    total_businesses: int
    by_status: Dict[str, int]
    by_domain: Dict[str, int]
    recent_registrations: Dict[str, int]


# ═══════════════════════════════════════════════════════════════════════════════
# PHONE LOOKUP
# ═══════════════════════════════════════════════════════════════════════════════


class PhoneLookupResponse(BaseModel):
    """Response for phone number lookup."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "found": True,
                "business_id": "sharma_advisory_hyd_001",
                "business_name": "Sharma Advisory Services",
                "status": "active",
            }
        }
    )

    found: bool = Field(..., description="Whether a business was found")
    business_id: Optional[str] = Field(None, description="Business ID if found")
    business_name: Optional[str] = Field(None, description="Business name if found")
    status: Optional[BusinessStatus] = Field(None, description="Business status if found")
