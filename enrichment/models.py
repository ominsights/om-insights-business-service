"""
Enrichment Data Models.

Pydantic models for the enrichment system.
Aligned with Frontend-Backend Contract v1.0.0 (2025-12-31)
"""

from datetime import datetime
from enum import Enum
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field


class EnrichmentStatus(str, Enum):
    """Overall enrichment process status."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskStatus(str, Enum):
    """Individual task status."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


# ═══════════════════════════════════════════════════════════════════════════════
# Service & Product Models (Generic - works for any business type)
# ═══════════════════════════════════════════════════════════════════════════════

class ServiceItem(BaseModel):
    """
    A service offered by the business.
    
    Examples by business type:
    - Hotel: "Deluxe Room", "Suite", "Airport Pickup"
    - Salon: "Haircut", "Facial", "Bridal Package"
    - Clinic: "General Consultation", "Blood Test", "X-Ray"
    - Gym: "Monthly Membership", "Personal Training"
    """
    name: str
    description: Optional[str] = None
    price: Optional[float] = None
    price_unit: Optional[str] = None  # "per night", "per session", "per hour"
    category: Optional[str] = None  # For grouping: "Rooms", "Spa", "Food"


class ProductItem(BaseModel):
    """
    A product sold by the business.
    
    Examples by business type:
    - Restaurant: Menu items
    - Retail: Products
    - Bakery: Items
    - Pharmacy: Medicines
    """
    name: str
    description: Optional[str] = None
    price: Optional[float] = None
    category: Optional[str] = None
    available: bool = True  # False if out of stock


# Keep MenuItem for backward compatibility (alias to ProductItem)
class MenuItem(BaseModel):
    """A menu item for food/beverage businesses. (Legacy - use ProductItem)"""
    name: str
    description: Optional[str] = None
    price: Optional[float] = None
    category: Optional[str] = None
    is_vegetarian: Optional[bool] = None
    is_available: bool = True


class FAQ(BaseModel):
    """A frequently asked question and answer."""
    question: str
    answer: str


class Photo(BaseModel):
    """A business photo."""
    url: str
    caption: Optional[str] = None
    source: Optional[str] = "website"  # "website", "google", "uploaded"


class OperatingHours(BaseModel):
    """Operating hours for a single day."""
    open: Optional[str] = "09:00"
    close: Optional[str] = "18:00"
    is_closed: Optional[bool] = False


class ReviewsSummary(BaseModel):
    """Summary of business reviews from Google."""
    rating: Optional[float] = None  # 4.5 (out of 5)
    total_count: Optional[int] = 0  # 127
    highlights: List[str] = Field(default_factory=list)  # ["Great Service", "Clean"]


class Policy(BaseModel):
    """Business policy (cancellation, return, etc.)."""
    title: str  # "Cancellation Policy"
    description: str  # "Free cancellation up to 24 hours..."


class SocialLinks(BaseModel):
    """Social media links."""
    instagram: Optional[str] = None
    facebook: Optional[str] = None
    youtube: Optional[str] = None
    twitter: Optional[str] = None
    linkedin: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════════
# AI Generated Data (Main Contract Schema)
# ═══════════════════════════════════════════════════════════════════════════════

class AIGeneratedData(BaseModel):
    """
    AI-generated business data for owner review.
    
    This schema is generic and works for ANY business type:
    hotel, restaurant, salon, clinic, retail, etc.
    
    Contract Version: 1.0.0 (2025-12-31)
    """
    
    # ─────────────────────────────────────────────────────────────────────────
    # CORE INFO (Required - Every business)
    # ─────────────────────────────────────────────────────────────────────────
    description: Optional[str] = None  # 2-3 sentence business summary
    tagline: Optional[str] = None  # Short catchy line (optional)
    
    # ─────────────────────────────────────────────────────────────────────────
    # OPERATING HOURS (From Google Business)
    # ─────────────────────────────────────────────────────────────────────────
    hours: Optional[Dict[str, OperatingHours]] = None
    
    # ─────────────────────────────────────────────────────────────────────────
    # SERVICES (Generic - works for any business)
    # ─────────────────────────────────────────────────────────────────────────
    services: List[ServiceItem] = Field(default_factory=list)
    
    # ─────────────────────────────────────────────────────────────────────────
    # PRODUCTS (For businesses that sell items)
    # ─────────────────────────────────────────────────────────────────────────
    products: Optional[List[ProductItem]] = None
    
    # Legacy field - kept for backward compatibility
    menu_items: List[MenuItem] = Field(default_factory=list)
    
    # ─────────────────────────────────────────────────────────────────────────
    # FAQS (AI-generated based on business type)
    # ─────────────────────────────────────────────────────────────────────────
    faqs: List[FAQ] = Field(default_factory=list)
    
    # ─────────────────────────────────────────────────────────────────────────
    # REVIEWS SUMMARY (From Google Business)
    # ─────────────────────────────────────────────────────────────────────────
    reviews: Optional[ReviewsSummary] = None
    
    # Legacy field - kept for backward compatibility
    reviews_summary: Optional[ReviewsSummary] = None
    
    # ─────────────────────────────────────────────────────────────────────────
    # PHOTOS (From Google Business / Website)
    # ─────────────────────────────────────────────────────────────────────────
    photos: List[Photo] = Field(default_factory=list)
    
    # ─────────────────────────────────────────────────────────────────────────
    # AMENITIES (Facilities/Features)
    # ─────────────────────────────────────────────────────────────────────────
    amenities: Optional[List[str]] = None  # ["Free WiFi", "Parking", "AC"]
    
    # ─────────────────────────────────────────────────────────────────────────
    # PAYMENT METHODS
    # ─────────────────────────────────────────────────────────────────────────
    payment_methods: Optional[List[str]] = None  # ["Cash", "Card", "UPI"]
    
    # ─────────────────────────────────────────────────────────────────────────
    # POLICIES (Business-specific rules)
    # ─────────────────────────────────────────────────────────────────────────
    policies: Optional[List[Policy]] = None
    
    # ─────────────────────────────────────────────────────────────────────────
    # SOCIAL LINKS (From website)
    # ─────────────────────────────────────────────────────────────────────────
    social_links: Optional[SocialLinks] = None
    
    # ─────────────────────────────────────────────────────────────────────────
    # HIGHLIGHTS (Special info worth highlighting)
    # ─────────────────────────────────────────────────────────────────────────
    highlights: Optional[List[str]] = None  # ["Near HITEC City", "Open 24 hours"]
    
    # ─────────────────────────────────────────────────────────────────────────
    # CONFIDENCE SCORES (Internal use)
    # ─────────────────────────────────────────────────────────────────────────
    confidence_scores: Dict[str, float] = Field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API response / MongoDB storage."""
        data = {}
        
        # Core info
        if self.description:
            data["description"] = self.description
        if self.tagline:
            data["tagline"] = self.tagline
        
        # Hours
        if self.hours:
            data["hours"] = {
                k: {"open": v.open, "close": v.close, "is_closed": v.is_closed}
                for k, v in self.hours.items()
            }
        
        # Services
        if self.services:
            data["services"] = [s.model_dump(exclude_none=True) for s in self.services]
        
        # Products
        if self.products:
            data["products"] = [p.model_dump(exclude_none=True) for p in self.products]
        
        # FAQs
        if self.faqs:
            data["faqs"] = [{"question": f.question, "answer": f.answer} for f in self.faqs]
        
        # Reviews (use new field name)
        if self.reviews:
            data["reviews"] = {
                "rating": self.reviews.rating,
                "total_count": self.reviews.total_count,
                "highlights": self.reviews.highlights
            }
        elif self.reviews_summary:
            # Backward compatibility
            data["reviews"] = {
                "rating": self.reviews_summary.rating,
                "total_count": self.reviews_summary.total_count,
                "highlights": self.reviews_summary.highlights
            }
        
        # Photos
        if self.photos:
            data["photos"] = [p.model_dump(exclude_none=True) for p in self.photos]
        
        # Amenities
        if self.amenities:
            data["amenities"] = self.amenities
        
        # Payment methods
        if self.payment_methods:
            data["payment_methods"] = self.payment_methods
        
        # Policies
        if self.policies:
            data["policies"] = [{"title": p.title, "description": p.description} for p in self.policies]
        
        # Social links
        if self.social_links:
            data["social_links"] = self.social_links.model_dump(exclude_none=True)
        
        # Highlights
        if self.highlights:
            data["highlights"] = self.highlights
        
        return data


class CrawlResult(BaseModel):
    """Result of crawling a single source."""
    url: str
    status: TaskStatus = TaskStatus.PENDING
    crawled_at: Optional[datetime] = None
    pages_crawled: int = 0
    raw_content: Optional[str] = None
    extracted_data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None


class EnrichmentProgress(BaseModel):
    """Progress tracking for enrichment tasks."""
    website_crawl: TaskStatus = TaskStatus.PENDING
    google_parse: TaskStatus = TaskStatus.PENDING
    document_parse: TaskStatus = TaskStatus.PENDING
    ai_generation: TaskStatus = TaskStatus.PENDING

    def to_dict(self) -> Dict[str, Dict[str, str]]:
        """Convert to contract format: {"task": {"status": "value"}}"""
        return {
            "website_crawl": {"status": self.website_crawl.value},
            "google_parse": {"status": self.google_parse.value},
            "document_parse": {"status": self.document_parse.value},
            "ai_generation": {"status": self.ai_generation.value},
        }


class EnrichmentResult(BaseModel):
    """Complete enrichment result."""
    status: EnrichmentStatus = EnrichmentStatus.PENDING
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    progress: EnrichmentProgress = Field(default_factory=EnrichmentProgress)
    ai_data: Optional[AIGeneratedData] = None
    crawl_results: Dict[str, Any] = Field(default_factory=dict)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API response (contract format)."""
        data = {
            "status": self.status.value,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "progress": self.progress.to_dict(),
            "error": self.error,
        }
        
        # AI data
        if self.ai_data:
            data["ai_data"] = self.ai_data.to_dict()
        
        # Sources (from crawl_results)
        if self.crawl_results:
            sources = {}
            if "website" in self.crawl_results:
                ws = self.crawl_results["website"]
                sources["website"] = {
                    "url": ws.get("url"),
                    "pages_crawled": ws.get("pages_crawled", 0),
                    "crawled_at": ws.get("crawled_at")
                }
            if "google" in self.crawl_results:
                gs = self.crawl_results["google"]
                sources["google"] = {
                    "url": gs.get("url"),
                    "parsed_at": gs.get("crawled_at")
                }
            if sources:
                data["sources"] = sources
        
        return data


# ═══════════════════════════════════════════════════════════════════════════════
# Document Models
# ═══════════════════════════════════════════════════════════════════════════════

class UploadedDocument(BaseModel):
    """Metadata for an uploaded document."""
    document_id: str
    filename: str
    url: str  # S3 URL or local path
    content_type: str
    size_bytes: int
    uploaded_at: datetime = Field(default_factory=datetime.utcnow)


class DataSources(BaseModel):
    """Data sources for enrichment."""
    website_url: Optional[str] = None
    google_business_url: Optional[str] = None
    documents: List[UploadedDocument] = Field(default_factory=list)


class VerifiedData(BaseModel):
    """
    User-verified business data (used by AI context engine).
    
    This is the source of truth after owner review.
    Stored in MongoDB as `verified_data` field.
    """
    # Core info
    description: Optional[str] = None
    tagline: Optional[str] = None
    
    # Operating hours
    hours: Optional[Dict[str, OperatingHours]] = None
    
    # Services & Products
    services: List[ServiceItem] = Field(default_factory=list)
    products: Optional[List[ProductItem]] = None
    menu_items: List[MenuItem] = Field(default_factory=list)  # Legacy
    
    # FAQs
    faqs: List[FAQ] = Field(default_factory=list)
    
    # Photos
    photos: List[Photo] = Field(default_factory=list)
    
    # Reviews (read-only from Google)
    reviews: Optional[ReviewsSummary] = None
    
    # Amenities & Payment
    amenities: Optional[List[str]] = None
    payment_methods: Optional[List[str]] = None
    
    # Policies
    policies: Optional[List[Policy]] = None
    
    # Social & Highlights
    social_links: Optional[SocialLinks] = None
    highlights: Optional[List[str]] = None
    
    # Metadata
    verified_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for MongoDB storage."""
        data = {}
        
        if self.description:
            data["description"] = self.description
        if self.tagline:
            data["tagline"] = self.tagline
        
        if self.hours:
            data["hours"] = {
                k: {"open": v.open, "close": v.close, "is_closed": v.is_closed}
                for k, v in self.hours.items()
            }
        
        if self.services:
            data["services"] = [s.model_dump(exclude_none=True) for s in self.services]
        
        if self.products:
            data["products"] = [p.model_dump(exclude_none=True) for p in self.products]
        
        if self.faqs:
            data["faqs"] = [{"question": f.question, "answer": f.answer} for f in self.faqs]
        
        if self.reviews:
            data["reviews"] = {
                "rating": self.reviews.rating,
                "total_count": self.reviews.total_count,
                "highlights": self.reviews.highlights
            }
        
        if self.photos:
            data["photos"] = [p.model_dump(exclude_none=True) for p in self.photos]
        
        if self.amenities:
            data["amenities"] = self.amenities
        
        if self.payment_methods:
            data["payment_methods"] = self.payment_methods
        
        if self.policies:
            data["policies"] = [{"title": p.title, "description": p.description} for p in self.policies]
        
        if self.social_links:
            data["social_links"] = self.social_links.model_dump(exclude_none=True)
        
        if self.highlights:
            data["highlights"] = self.highlights
        
        if self.verified_at:
            data["verified_at"] = self.verified_at.isoformat()
        
        return data
