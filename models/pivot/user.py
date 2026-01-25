"""
User Models for Pivot
=====================

Updated user model for Professional Intelligence Tools pivot.
Users are now professionals (lawyers, CAs, consultants) not business owners.
"""

from datetime import datetime
from enum import Enum
from typing import Optional, Dict, Any, List

from pydantic import BaseModel, Field, EmailStr


class UserRole(str, Enum):
    """User role types."""
    PROFESSIONAL = "professional"  # Standard user (lawyer, CA, etc.)
    ADMIN = "admin"                # Platform admin
    SUPER_ADMIN = "super_admin"    # Full platform access


class UserStatus(str, Enum):
    """User account status."""
    PENDING_VERIFICATION = "pending_verification"
    VERIFIED = "verified"
    SUSPENDED = "suspended"


class SubscriptionTier(str, Enum):
    """Subscription tiers."""
    FREE = "free"
    PRO = "pro"
    ENTERPRISE = "enterprise"


class Subscription(BaseModel):
    """User subscription details."""
    
    tier: SubscriptionTier = Field(
        default=SubscriptionTier.FREE,
        description="Subscription tier"
    )
    started_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="When subscription started"
    )
    expires_at: Optional[datetime] = Field(
        None,
        description="When subscription expires (null for free)"
    )
    stripe_customer_id: Optional[str] = Field(
        None,
        description="Stripe customer ID"
    )
    stripe_subscription_id: Optional[str] = Field(
        None,
        description="Stripe subscription ID"
    )
    
    def is_active(self) -> bool:
        """Check if subscription is active."""
        if self.tier == SubscriptionTier.FREE:
            return True
        if self.expires_at is None:
            return True
        return datetime.utcnow() < self.expires_at
    
    def is_pro_or_above(self) -> bool:
        """Check if user has pro or enterprise tier."""
        return self.tier in [SubscriptionTier.PRO, SubscriptionTier.ENTERPRISE]


class Usage(BaseModel):
    """User usage tracking."""
    
    queries_this_month: int = Field(default=0, description="Queries used this month")
    queries_limit: int = Field(default=50, description="Monthly query limit")
    storage_used_mb: float = Field(default=0.0, description="Storage used in MB")
    storage_limit_mb: float = Field(default=500.0, description="Storage limit in MB")
    documents_count: int = Field(default=0, description="Number of documents")
    
    def can_query(self) -> bool:
        """Check if user can make more queries."""
        # Unlimited for pro users (limit = -1)
        if self.queries_limit == -1:
            return True
        return self.queries_this_month < self.queries_limit
    
    def can_upload(self, file_size_mb: float) -> bool:
        """Check if user can upload a file of given size."""
        return (self.storage_used_mb + file_size_mb) <= self.storage_limit_mb



class User(BaseModel):
    """
    User account entity for pivot.
    
    Represents a professional user (lawyer, CA, consultant) who:
    - Uploads documents
    - Uses AI tools to query their data
    - Has a subscription tier
    """
    
    # Identity
    user_id: str = Field(..., description="Unique user identifier")
    email: str = Field(..., description="User email (unique)")
    phone: str = Field(..., description="User phone number (unique)")
    password_hash: str = Field(..., description="Bcrypt hashed password")
    
    # Profile
    name: str = Field(..., description="User's full name")
    avatar_url: Optional[str] = Field(None, description="Profile picture URL")
    
    # Professional Info (NEW for pivot)
    vertical: str = Field(
        default="legal",
        description="Professional vertical: legal, ca, consulting, etc."
    )
    practice_area: Optional[str] = Field(
        None,
        description="Specialization: litigation, corporate, property, etc."
    )
    firm_name: Optional[str] = Field(
        None,
        description="Firm or practice name"
    )
    firm_size: Optional[str] = Field(
        None,
        description="Firm size: solo, small, medium"
    )
    
    # Role & Permissions
    role: UserRole = Field(
        default=UserRole.PROFESSIONAL,
        description="User role"
    )
    
    # Subscription
    subscription: Subscription = Field(
        default_factory=Subscription,
        description="Subscription details"
    )
    
    # Usage Tracking
    usage: Usage = Field(
        default_factory=Usage,
        description="Usage tracking"
    )
    
    # Status
    status: UserStatus = Field(
        default=UserStatus.PENDING_VERIFICATION,
        description="Account status"
    )
    email_verified: bool = Field(default=False, description="Email verified")
    phone_verified: bool = Field(default=False, description="Phone verified")
    
    # Timestamps
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Account creation timestamp"
    )
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Last update timestamp"
    )
    last_login: Optional[datetime] = Field(
        None,
        description="Last successful login"
    )
    
    # Soft delete
    is_active: bool = Field(default=True, description="Soft delete flag")
    deleted_at: Optional[datetime] = Field(None, description="Deletion timestamp")

    def to_mongo_dict(self) -> Dict[str, Any]:
        """Convert to MongoDB document format."""
        data = self.model_dump()
        data["_id"] = self.user_id
        return data

    @classmethod
    def from_mongo_dict(cls, data: Dict[str, Any]) -> "User":
        """Create from MongoDB document."""
        if "_id" in data:
            data["user_id"] = data.pop("_id")
        return cls(**data)

    def is_admin(self) -> bool:
        """Check if user has admin privileges."""
        return self.role in [UserRole.ADMIN, UserRole.SUPER_ADMIN]
    
    def can_use_tool(self, tool_tier: str) -> bool:
        """Check if user can use a tool of given tier."""
        tier_hierarchy = {
            SubscriptionTier.FREE: ["free"],
            SubscriptionTier.PRO: ["free", "pro"],
            SubscriptionTier.ENTERPRISE: ["free", "pro", "enterprise"]
        }
        allowed_tiers = tier_hierarchy.get(self.subscription.tier, ["free"])
        return tool_tier in allowed_tiers
    
    def get_usage_limits(self) -> Dict[str, Any]:
        """Get usage limits based on subscription tier."""
        limits = {
            SubscriptionTier.FREE: {
                "queries_limit": 50,
                "storage_limit_mb": 500,
            },
            SubscriptionTier.PRO: {
                "queries_limit": -1,  # Unlimited
                "storage_limit_mb": 10240,  # 10GB
            },
            SubscriptionTier.ENTERPRISE: {
                "queries_limit": -1,
                "storage_limit_mb": 102400,  # 100GB
            }
        }
        return limits.get(self.subscription.tier, limits[SubscriptionTier.FREE])


class Session(BaseModel):
    """User session for refresh token management."""
    
    session_id: str = Field(..., description="Unique session identifier")
    user_id: str = Field(..., description="Associated user ID")
    refresh_token_hash: str = Field(..., description="Hashed refresh token")
    
    device_info: Dict[str, str] = Field(
        default_factory=dict,
        description="Device/browser information"
    )
    
    is_valid: bool = Field(default=True, description="Whether session is active")
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime = Field(..., description="Session expiry")
    last_used_at: datetime = Field(default_factory=datetime.utcnow)

    def to_mongo_dict(self) -> Dict[str, Any]:
        """Convert to MongoDB document format."""
        data = self.model_dump()
        data["_id"] = self.session_id
        return data

    @classmethod
    def from_mongo_dict(cls, data: Dict[str, Any]) -> "Session":
        """Create from MongoDB document."""
        if "_id" in data:
            data["session_id"] = data.pop("_id")
        return cls(**data)


class OTPCode(BaseModel):
    """OTP code for verification."""
    
    phone: str = Field(..., description="Phone number")
    otp_hash: str = Field(..., description="Hashed OTP code")
    purpose: str = Field(..., description="OTP purpose")
    
    attempts: int = Field(default=0, description="Failed attempts")
    is_used: bool = Field(default=False, description="Whether used")
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime = Field(..., description="OTP expiry")
    
    user_id: Optional[str] = Field(None, description="Associated user ID")

    def to_mongo_dict(self) -> Dict[str, Any]:
        """Convert to MongoDB document format."""
        return self.model_dump()

    @classmethod
    def from_mongo_dict(cls, data: Dict[str, Any]) -> "OTPCode":
        """Create from MongoDB document."""
        if "_id" in data:
            del data["_id"]
        return cls(**data)
