"""
Enrichment Data Models.

Pydantic models for the enrichment system.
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


class ServiceItem(BaseModel):
    """A service or amenity offered by the business."""
    name: str
    description: Optional[str] = None
    price: Optional[float] = None
    category: Optional[str] = None


class MenuItem(BaseModel):
    """A menu item for food/beverage businesses."""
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
    category: Optional[str] = None


class Photo(BaseModel):
    """A business photo."""
    url: str
    caption: Optional[str] = None
    source: str = "website"  # "website", "google", "uploaded"


class OperatingHours(BaseModel):
    """Operating hours for a single day."""
    open: str = "09:00"
    close: str = "18:00"
    is_24h: bool = False
    is_closed: bool = False


class ReviewsSummary(BaseModel):
    """Summary of business reviews."""
    average_rating: Optional[float] = None
    total_reviews: int = 0
    highlights: List[str] = Field(default_factory=list)


class AIGeneratedData(BaseModel):
    """AI-generated business data for review."""
    description: Optional[str] = None
    hours: Optional[Dict[str, OperatingHours]] = None
    services: List[ServiceItem] = Field(default_factory=list)
    menu_items: List[MenuItem] = Field(default_factory=list)
    faqs: List[FAQ] = Field(default_factory=list)
    photos: List[Photo] = Field(default_factory=list)
    reviews_summary: Optional[ReviewsSummary] = None
    confidence_scores: Dict[str, float] = Field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for MongoDB storage."""
        data = self.model_dump()
        # Convert nested models
        if self.hours:
            data["hours"] = {k: v.model_dump() for k, v in self.hours.items()}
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

    def to_dict(self) -> Dict[str, str]:
        return {
            "website_crawl": self.website_crawl.value,
            "google_parse": self.google_parse.value,
            "document_parse": self.document_parse.value,
            "ai_generation": self.ai_generation.value,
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
        """Convert to dictionary for MongoDB storage."""
        data = {
            "status": self.status.value,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "progress": self.progress.to_dict(),
            "error": self.error,
            "crawl_results": self.crawl_results,
        }
        if self.ai_data:
            data["ai_data"] = self.ai_data.to_dict()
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
    """User-verified business data (used by context engine)."""
    description: Optional[str] = None
    hours: Optional[Dict[str, OperatingHours]] = None
    services: List[ServiceItem] = Field(default_factory=list)
    menu_items: List[MenuItem] = Field(default_factory=list)
    faqs: List[FAQ] = Field(default_factory=list)
    photos: List[Photo] = Field(default_factory=list)
    verified_at: Optional[datetime] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for MongoDB storage."""
        data = self.model_dump()
        if self.hours:
            data["hours"] = {k: v.model_dump() for k, v in self.hours.items()}
        return data
