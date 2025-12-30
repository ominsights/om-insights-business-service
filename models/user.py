"""
User entity model.

Represents a user account in OmInsights platform.
Users can be business owners or internal admins.
"""

from datetime import datetime
from enum import Enum
from typing import Optional, Dict, Any

from pydantic import BaseModel, Field, EmailStr


class UserRole(str, Enum):
    """User role types."""
    
    BUSINESS_OWNER = "business_owner"  # Can manage their own business
    ADMIN = "admin"                     # Can manage all businesses
    SUPER_ADMIN = "super_admin"         # Full platform access


class UserStatus(str, Enum):
    """User account status."""
    
    PENDING_VERIFICATION = "pending_verification"  # Awaiting phone/email verification
    VERIFIED = "verified"                          # Account verified and active
    SUSPENDED = "suspended"                        # Account suspended


class User(BaseModel):
    """
    User account entity.
    
    Represents a registered user who can:
    - Own and manage a business (business_owner role)
    - Administer the platform (admin/super_admin role)
    """
    
    # Identity
    user_id: str = Field(..., description="Unique user identifier")
    email: str = Field(..., description="User email (unique)")
    phone: str = Field(..., description="User phone number (unique)")
    password_hash: str = Field(..., description="Bcrypt hashed password")
    
    # Profile
    name: str = Field(..., description="User's full name")
    avatar_url: Optional[str] = Field(None, description="Profile picture URL")
    
    # Role & Permissions
    role: UserRole = Field(
        default=UserRole.BUSINESS_OWNER,
        description="User role determining permissions"
    )
    
    # Business Association
    business_id: Optional[str] = Field(
        None,
        description="Associated business ID (for business owners)"
    )
    
    # Status
    status: UserStatus = Field(
        default=UserStatus.PENDING_VERIFICATION,
        description="Account status"
    )
    is_verified: bool = Field(
        default=False,
        description="Whether phone/email is verified"
    )
    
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
        description="Last successful login timestamp"
    )
    
    # Metadata
    metadata: Dict[str, Any] = Field(
        default_factory=lambda: {
            "registration_source": "web",
            "referral_code": None,
        },
        description="Additional metadata"
    )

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

    def can_access_business(self, business_id: str) -> bool:
        """Check if user can access a specific business."""
        if self.is_admin():
            return True
        return self.business_id == business_id


class Session(BaseModel):
    """
    User session for refresh token management.
    
    Stores refresh tokens with device info for security.
    """
    
    session_id: str = Field(..., description="Unique session identifier")
    user_id: str = Field(..., description="Associated user ID")
    refresh_token_hash: str = Field(..., description="Hashed refresh token")
    
    # Device info for security
    device_info: Dict[str, str] = Field(
        default_factory=dict,
        description="Device/browser information"
    )
    
    # Status
    is_valid: bool = Field(default=True, description="Whether session is active")
    
    # Timestamps
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Session creation timestamp"
    )
    expires_at: datetime = Field(..., description="Session expiry timestamp")
    last_used_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="Last token refresh timestamp"
    )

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
    """
    OTP code for verification.
    
    Used for phone verification, password reset, etc.
    """
    
    phone: str = Field(..., description="Phone number OTP was sent to")
    otp_hash: str = Field(..., description="Hashed OTP code")
    purpose: str = Field(
        ...,
        description="OTP purpose: phone_verification, password_reset, whatsapp_verification"
    )
    
    # Attempt tracking
    attempts: int = Field(default=0, description="Failed verification attempts")
    is_used: bool = Field(default=False, description="Whether OTP has been used")
    
    # Timestamps
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="OTP creation timestamp"
    )
    expires_at: datetime = Field(..., description="OTP expiry timestamp")
    
    # Optional user association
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
