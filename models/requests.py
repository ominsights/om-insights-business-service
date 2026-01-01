"""
API Request and Response models.

Defines the contract for all API endpoints with OpenAPI schema enhancements.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field, field_validator, ConfigDict
import re

from .business import BusinessStatus, Location, Contact, ToolConfig


# ═══════════════════════════════════════════════════════════════════════════════
# REGISTRATION
# ═══════════════════════════════════════════════════════════════════════════════

class RegisterBusinessRequest(BaseModel):
    """
    Request to register a new business.
    
    This is the first step in the business onboarding flow. After registration,
    an OTP will be sent to the WhatsApp number for verification.
    """
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_name": "Drunken Monkey Cafe",
                "domain": "food_beverage",
                "subdomain": "cafe",
                "category": "cafe",
                "city": "Hyderabad",
                "area": "Jubilee Hills",
                "address": "Road No. 36, Jubilee Hills",
                "whatsapp_number": "+919876543210",
                "owner_name": "Rahul Sharma",
                "email": "rahul@drunkenmonkey.in",
                "website_url": "https://drunkenmonkey.in",
                "google_business_url": "https://google.com/search?q=drunken+monkey+cafe+hyderabad"
            }
        }
    )
    
    business_name: str = Field(
        ..., 
        min_length=2, 
        max_length=100,
        description="Name of the business as it should appear to customers",
        examples=["Drunken Monkey Cafe", "Apollo Clinic", "Urban Salon"]
    )
    domain: str = Field(
        ...,
        description="Business domain for tool loading (e.g., food_beverage, healthcare, services)",
        examples=["food_beverage", "healthcare", "beauty_wellness", "retail", "services", "education", "hospitality"]
    )
    subdomain: str = Field(
        ...,
        description="Business subdomain for specific tool loading (e.g., cafe, restaurant, clinic)",
        examples=["cafe", "restaurant", "clinic", "salon", "hotel", "motel"]
    )
    category: str = Field(
        ...,
        description="Business category (legacy field, same as subdomain)",
        examples=["cafe", "restaurant", "clinic", "salon"]
    )
    city: str = Field(
        ..., 
        min_length=2, 
        description="City where the business is located",
        examples=["Hyderabad", "Mumbai", "Bangalore"]
    )
    area: str = Field(
        ..., 
        min_length=2, 
        description="Area/locality within the city",
        examples=["Jubilee Hills", "Bandra West", "Koramangala"]
    )
    address: Optional[str] = Field(
        None,
        description="Full street address",
        examples=["Plot 123, Road No. 36, Jubilee Hills"]
    )
    whatsapp_number: str = Field(
        ...,
        description="WhatsApp number for customer communication. "
                    "Must include country code (e.g., +91 for India)",
        examples=["+919876543210", "+918765432109"]
    )
    
    # Optional fields
    owner_name: str = Field(
        ..., 
        min_length=2, 
        description="Full name of the business owner",
        examples=["Rahul Sharma", "Priya Patel"]
    )
    owner_email: Optional[str] = Field(
        None, 
        description="Owner's email address for account notifications",
        examples=["owner@business.com"]
    )
    email: Optional[str] = Field(
        None, 
        description="Business email (alias for owner_email)",
        examples=["info@business.com"]
    )
    
    # Data Sources for Enrichment (Required for AI enrichment)
    website_url: str = Field(
        ...,
        description="Business website URL (required for AI enrichment)",
        examples=["https://mybusiness.com", "https://drunkenmonkey.in"]
    )
    google_business_url: str = Field(
        ...,
        description="Google Business URL for hours, reviews, photos extraction (required)",
        examples=["https://google.com/search?q=my+business", "https://maps.google.com/?cid=123456789"]
    )

    @field_validator("whatsapp_number")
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
    """Response after business registration."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_id": "drunken_monkey_hyd_001",
                "status": "draft",
                "next_step": "otp_verification",
                "otp_sent_to": "+919876543210",
                "message": "Registration started for Drunken Monkey Cafe. Please verify your WhatsApp number with the OTP sent to +919876543210."
            }
        }
    )
    
    business_id: str = Field(
        ..., 
        description="Generated unique business ID (format: name_city_sequence)",
        examples=["drunken_monkey_hyd_001"]
    )
    status: BusinessStatus = Field(
        ..., 
        description="Initial status (always 'draft' after registration)"
    )
    next_step: str = Field(
        ..., 
        description="Next step in onboarding flow",
        examples=["otp_verification", "complete_profile"]
    )
    otp_sent_to: str = Field(
        ..., 
        description="Phone number OTP was sent to"
    )
    message: str = Field(
        ..., 
        description="User-friendly message explaining next steps"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# OTP VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

class VerifyOTPRequest(BaseModel):
    """
    Request to verify OTP sent to WhatsApp.
    
    The OTP is valid for 10 minutes and allows 3 attempts.
    """
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_id": "drunken_monkey_hyd_001",
                "otp": "123456"
            }
        }
    )
    
    business_id: str = Field(
        ..., 
        description="Business ID received from registration",
        examples=["drunken_monkey_hyd_001"]
    )
    otp: str = Field(
        ..., 
        min_length=4, 
        max_length=8,
        description="6-digit OTP received on WhatsApp",
        examples=["123456"]
    )


class VerifyOTPResponse(BaseModel):
    """Response after OTP verification attempt."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "success": True,
                    "business_id": "drunken_monkey_hyd_001",
                    "status": "pending",
                    "message": "WhatsApp number verified successfully! Please complete your business profile.",
                    "next_step": "complete_profile"
                },
                {
                    "success": False,
                    "business_id": "drunken_monkey_hyd_001",
                    "status": "draft",
                    "message": "Invalid OTP. 2 attempts remaining.",
                    "attempts_remaining": 2
                }
            ]
        }
    )
    
    success: bool = Field(..., description="Whether verification succeeded")
    business_id: str = Field(..., description="Business ID")
    status: BusinessStatus = Field(..., description="Updated business status")
    message: str = Field(..., description="User-friendly message")
    next_step: Optional[str] = Field(
        None, 
        description="Next step if successful (e.g., 'complete_profile')"
    )
    attempts_remaining: Optional[int] = Field(
        None, 
        description="Remaining verification attempts if failed"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS PROFILE
# ═══════════════════════════════════════════════════════════════════════════════

class UpdateBusinessRequest(BaseModel):
    """
    Request to update business profile.
    
    All fields are optional - only provided fields will be updated.
    """
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_name": "Drunken Monkey Cafe & Lounge",
                "address": "Road No. 36, Jubilee Hills",
                "landmark": "Near KBR Park",
                "pincode": "500033",
                "website": "https://drunkenmonkey.in"
            }
        }
    )
    
    business_name: Optional[str] = Field(
        None, 
        min_length=2, 
        max_length=100,
        description="Updated business name"
    )
    category: Optional[str] = Field(
        None,
        description="Updated category (changes available tools)"
    )
    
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
                "business_id": "drunken_monkey_hyd_001",
                "business_name": "Drunken Monkey Cafe",
                "category": "cafe",
                "domain": "food_beverage",
                "subdomain": "cafe",
                "location": {
                    "city": "Hyderabad",
                    "area": "Jubilee Hills",
                    "address": "Road No. 36",
                    "pincode": "500033"
                },
                "contact": {
                    "phone": "+919876543210",
                    "whatsapp": "+919876543210",
                    "website": "https://drunkenmonkey.in"
                },
                "owner_name": "Rahul Sharma",
                "owner_email": "rahul@drunkenmonkey.in",
                "status": "live",
                "whatsapp_verified": True,
                "tool_config": {
                    "custom_tools": [],
                    "disabled_tools": []
                },
                "plan": "free",
                "created_at": "2025-01-15T10:30:00Z",
                "updated_at": "2025-01-15T12:00:00Z",
                "activated_at": "2025-01-15T11:00:00Z"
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
    whatsapp_verified: bool
    
    tool_config: ToolConfig
    
    plan: str
    
    created_at: datetime
    updated_at: datetime
    activated_at: Optional[datetime]


# ═══════════════════════════════════════════════════════════════════════════════
# STATUS MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

class ChangeStatusRequest(BaseModel):
    """
    Request to change business status.
    
    Status transitions follow the lifecycle:
    draft → pending → verified → live
    Any status can transition to suspended.
    """
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "new_status": "live",
                "reason": "Profile complete and verified"
            }
        }
    )
    
    new_status: BusinessStatus = Field(
        ..., 
        description="Target status. Valid transitions: draft→pending→verified→live, any→suspended"
    )
    reason: Optional[str] = Field(
        None, 
        description="Reason for status change (required for suspension)"
    )


class ChangeStatusResponse(BaseModel):
    """Response after status change."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_id": "drunken_monkey_hyd_001",
                "previous_status": "verified",
                "new_status": "live",
                "changed_at": "2025-01-15T11:00:00Z",
                "message": "Business is live! Your AI assistant is now active."
            }
        }
    )
    
    business_id: str
    previous_status: BusinessStatus
    new_status: BusinessStatus
    changed_at: datetime
    message: str


# ═══════════════════════════════════════════════════════════════════════════════
# TOOL CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

class ToolConfigRequest(BaseModel):
    """
    Request to update tool configuration.
    
    Tools are organized in layers:
    - Universal: Available to all businesses
    - Domain: Based on business domain (food_beverage, healthcare, etc.)
    - Subdomain: Based on subdomain (cafe, restaurant, clinic, etc.)
    - Custom: Business-specific additions
    """
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "enable_tools": ["custom_loyalty_program"],
                "disable_tools": ["wifi_info"]
            }
        }
    )
    
    enable_tools: List[str] = Field(
        default_factory=list,
        description="Tools to enable (adds to custom_tools if not standard)"
    )
    disable_tools: List[str] = Field(
        default_factory=list,
        description="Tools to disable (adds to disabled_tools)"
    )


class ToolInfo(BaseModel):
    """Information about a single tool."""
    
    name: str = Field(..., description="Tool identifier")
    description: str = Field(..., description="What the tool does")
    layer: str = Field(
        ..., 
        description="Tool layer: universal, domain, subdomain, or custom"
    )
    enabled: bool = Field(..., description="Whether tool is currently enabled")


class ToolsResponse(BaseModel):
    """Response containing tool configuration."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_id": "drunken_monkey_hyd_001",
                "domain": "food_beverage",
                "subdomain": "cafe",
                "available_tools": [
                    {"name": "get_business_info", "description": "Get business location, hours, contact", "layer": "universal", "enabled": True},
                    {"name": "search_menu", "description": "Search menu items", "layer": "domain", "enabled": True},
                    {"name": "wifi_info", "description": "Get WiFi details", "layer": "subdomain", "enabled": False}
                ],
                "custom_tools": [],
                "disabled_tools": ["wifi_info"],
                "total_enabled": 2
            }
        }
    )
    
    business_id: str
    domain: str
    subdomain: str
    
    available_tools: List[ToolInfo]
    custom_tools: List[str]
    disabled_tools: List[str]
    
    total_enabled: int


# ═══════════════════════════════════════════════════════════════════════════════
# COMMON RESPONSES
# ═══════════════════════════════════════════════════════════════════════════════

class ErrorResponse(BaseModel):
    """Standard error response."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "error": "validation_error",
                "message": "Invalid phone number format",
                "details": {"field": "whatsapp_number", "value": "12345"}
            }
        }
    )
    
    error: str = Field(
        ..., 
        description="Error type (e.g., validation_error, not_found, unauthorized)"
    )
    message: str = Field(
        ..., 
        description="Human-readable error message"
    )
    details: Optional[Dict[str, Any]] = Field(
        None, 
        description="Additional error details"
    )


class HealthResponse(BaseModel):
    """Health check response."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "healthy",
                "service": "business-service",
                "version": "1.0.0",
                "timestamp": "2025-01-15T10:30:00Z"
            }
        }
    )
    
    status: str = Field(default="healthy", description="Service health status")
    service: str = Field(default="business-service", description="Service name")
    version: str = Field(default="1.0.0", description="Service version")
    timestamp: datetime = Field(
        default_factory=datetime.utcnow,
        description="Current server timestamp"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS LIST & SEARCH
# ═══════════════════════════════════════════════════════════════════════════════

class BusinessListItem(BaseModel):
    """Simplified business info for list view."""
    
    business_id: str
    business_name: str
    category: str
    domain: str
    subdomain: str
    city: str
    area: str
    whatsapp: str
    status: BusinessStatus
    whatsapp_verified: bool
    created_at: datetime


class ListBusinessesResponse(BaseModel):
    """Response for business list endpoint."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "items": [
                    {
                        "business_id": "drunken_monkey_hyd_001",
                        "business_name": "Drunken Monkey Cafe",
                        "category": "cafe",
                        "domain": "food_beverage",
                        "subdomain": "cafe",
                        "city": "Hyderabad",
                        "area": "Jubilee Hills",
                        "whatsapp": "+919876543210",
                        "status": "live",
                        "whatsapp_verified": True,
                        "created_at": "2025-01-01T10:00:00Z"
                    }
                ],
                "total": 100,
                "page": 1,
                "page_size": 10,
                "total_pages": 10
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
                "by_status": {
                    "draft": 2,
                    "pending": 3,
                    "verified": 5,
                    "live": 18,
                    "suspended": 1
                },
                "by_domain": {
                    "food_beverage": 15,
                    "retail": 5,
                    "healthcare": 3,
                    "services": 1
                },
                "recent_registrations": {
                    "today": 2,
                    "this_week": 8,
                    "this_month": 15
                }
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
                "business_id": "drunken_monkey_hyd_001",
                "business_name": "Drunken Monkey Cafe",
                "status": "live",
                "whatsapp_verified": True
            }
        }
    )
    
    found: bool = Field(..., description="Whether a business was found")
    business_id: Optional[str] = Field(None, description="Business ID if found")
    business_name: Optional[str] = Field(None, description="Business name if found")
    status: Optional[BusinessStatus] = Field(None, description="Business status if found")
    whatsapp_verified: Optional[bool] = Field(None, description="Verification status if found")


# ═══════════════════════════════════════════════════════════════════════════════
# ENRICHMENT
# ═══════════════════════════════════════════════════════════════════════════════

class EnrichmentDataResponse(BaseModel):
    """
    Response containing enrichment status and AI-generated data.
    
    Contract Version: 1.0.0 (2025-12-31)
    """
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "status": "completed",
                "started_at": "2025-01-15T10:30:00Z",
                "completed_at": "2025-01-15T10:35:00Z",
                "progress": {
                    "website_crawl": {"status": "completed"},
                    "google_parse": {"status": "completed"},
                    "document_parse": {"status": "skipped"},
                    "ai_generation": {"status": "completed"}
                },
                "ai_data": {
                    "description": "Elysium Studio Suites in Madhapur offers comfortable studio apartments...",
                    "tagline": "Your home away from home",
                    "hours": {
                        "monday": {"open": "00:00", "close": "23:59", "is_closed": False}
                    },
                    "services": [
                        {"name": "Studio Suite", "description": "Spacious studio", "price": 2500, "price_unit": "per night", "category": "Rooms"}
                    ],
                    "products": None,
                    "faqs": [
                        {"question": "What is check-in time?", "answer": "Check-in is at 2 PM."}
                    ],
                    "reviews": {
                        "rating": 4.3,
                        "total_count": 89,
                        "highlights": ["Clean Rooms", "Great Location"]
                    },
                    "photos": [
                        {"url": "https://...", "caption": "Lobby", "source": "google"}
                    ],
                    "amenities": ["Free WiFi", "Parking", "AC"],
                    "payment_methods": ["Cash", "Card", "UPI"],
                    "policies": [
                        {"title": "Cancellation", "description": "Free cancellation up to 24 hours..."}
                    ],
                    "social_links": {
                        "instagram": "https://instagram.com/elysiumsuites"
                    },
                    "highlights": ["5 minutes from HITEC City", "Long-stay discounts"]
                },
                "sources": {
                    "website": {"url": "https://example.com", "pages_crawled": 5, "crawled_at": "2025-01-15T10:31:00Z"},
                    "google": {"url": "https://google.com/...", "parsed_at": "2025-01-15T10:32:00Z"}
                }
            }
        }
    )
    
    status: str = Field(..., description="Enrichment status: pending, in_progress, completed, failed")
    started_at: Optional[datetime] = Field(None, description="When enrichment started")
    completed_at: Optional[datetime] = Field(None, description="When enrichment completed")
    error: Optional[str] = Field(None, description="Error message if failed")
    progress: Optional[Dict[str, Dict[str, str]]] = Field(None, description="Progress of individual tasks with status objects")
    ai_data: Optional[Dict[str, Any]] = Field(None, description="AI-generated business data (contract v1.0.0)")
    sources: Optional[Dict[str, Any]] = Field(None, description="Data source information")


class SubmitEnrichmentRequest(BaseModel):
    """
    Request to submit user-reviewed enrichment data.
    
    Contract Version: 1.0.0 (2025-12-31)
    All fields are optional - only provided fields will be saved.
    """
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "description": "Elysium Studio Suites in Madhapur offers comfortable studio apartments...",
                "tagline": "Your home away from home",
                "hours": {
                    "monday": {"open": "00:00", "close": "23:59", "is_closed": False},
                    "tuesday": {"open": "00:00", "close": "23:59", "is_closed": False}
                },
                "services": [
                    {"name": "Studio Suite", "description": "Spacious studio", "price": 2500, "price_unit": "per night", "category": "Rooms"}
                ],
                "products": [],
                "faqs": [
                    {"question": "What is check-in time?", "answer": "Check-in is at 2 PM."}
                ],
                "amenities": ["Free WiFi", "Parking", "AC"],
                "payment_methods": ["Cash", "Card", "UPI"],
                "policies": [
                    {"title": "Cancellation", "description": "Free cancellation up to 24 hours..."}
                ],
                "highlights": ["5 minutes from HITEC City", "Long-stay discounts"]
            }
        }
    )
    
    # Core info
    description: Optional[str] = Field(None, description="Business description (2-3 sentences)")
    tagline: Optional[str] = Field(None, description="Short catchy tagline")
    
    # Operating hours
    hours: Optional[Dict[str, Any]] = Field(None, description="Operating hours by day")
    
    # Services & Products
    services: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Services offered")
    products: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Products sold")
    menu_items: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Menu items (legacy, use products)")
    
    # FAQs
    faqs: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="FAQs")
    
    # Photos (read-only, but can be submitted)
    photos: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Photo URLs")
    
    # Amenities & Payment
    amenities: Optional[List[str]] = Field(default_factory=list, description="Amenities/facilities")
    payment_methods: Optional[List[str]] = Field(default_factory=list, description="Accepted payment methods")
    
    # Policies
    policies: Optional[List[Dict[str, Any]]] = Field(default_factory=list, description="Business policies")
    
    # Highlights
    highlights: Optional[List[str]] = Field(default_factory=list, description="Business highlights/USPs")


class SubmitEnrichmentResponse(BaseModel):
    """Response after submitting enrichment data."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "success": True,
                "message": "Profile verified successfully",
                "data": {
                    "business_id": "drunken_monkey_hyd_001",
                    "status": "verified",
                    "verified_at": "2025-01-15T11:00:00Z"
                }
            }
        }
    )
    
    success: bool
    message: str
    data: Optional[Dict[str, Any]] = None


class GoLiveResponse(BaseModel):
    """Response after activating a business."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "success": True,
                "message": "Your business is now live!",
                "data": {
                    "business_id": "drunken_monkey_hyd_001",
                    "status": "live",
                    "activated_at": "2025-01-15T11:05:00Z",
                    "whatsapp_number": "+919876543210"
                }
            }
        }
    )
    
    success: bool
    message: str
    data: Optional[Dict[str, Any]] = None


class RegisterWithEnrichmentRequest(BaseModel):
    """
    Extended registration request with enrichment data sources.
    
    Includes website URL, Google Business URL, and optional document uploads.
    """
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_name": "Elysium Studio Suites",
                "domain": "hospitality",
                "subdomain": "hotel",
                "category": "hotel",
                "city": "Hyderabad",
                "area": "Madhapur",
                "address": "Plot 123, Hitech City",
                "whatsapp_number": "+919876543210",
                "owner_name": "Yaswanth Muppala",
                "owner_email": "info@elysiumstudiosuites.com",
                "website_url": "https://elysiumstudiosuites.com",
                "google_business_url": "https://google.com/search?q=elysium+studio+suites+madhapur"
            }
        }
    )
    
    # Basic Info
    business_name: str = Field(..., min_length=2, max_length=100)
    domain: str = Field(..., description="Business domain")
    subdomain: str = Field(..., description="Business subdomain")
    category: str = Field(..., description="Business category")
    city: str = Field(..., min_length=2)
    area: str = Field(..., min_length=2)
    address: Optional[str] = Field(None, description="Full street address")
    
    # Data Sources (for enrichment)
    website_url: str = Field(..., description="Business website URL (required for enrichment)")
    google_business_url: Optional[str] = Field(None, description="Google Business URL")
    
    # Contact
    whatsapp_number: str = Field(..., description="WhatsApp number with country code")
    email: Optional[str] = Field(None, description="Business email")
    owner_name: str = Field(..., min_length=2)
    owner_email: Optional[str] = Field(None)

    @field_validator("whatsapp_number")
    @classmethod
    def validate_phone(cls, v: str) -> str:
        """Validate and normalize phone number."""
        cleaned = re.sub(r"[\s\-\(\)]", "", v)
        
        if not cleaned.startswith("+"):
            if cleaned.startswith("91") and len(cleaned) == 12:
                cleaned = "+" + cleaned
            elif len(cleaned) == 10:
                cleaned = "+91" + cleaned
            else:
                raise ValueError("Invalid phone number format")
        
        if not re.match(r"^\+\d{10,15}$", cleaned):
            raise ValueError("Phone number must be 10-15 digits with country code")
        
        return cleaned
