"""
Auth Request and Response models.

Defines the contract for authentication and user management endpoints.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field, EmailStr, field_validator, ConfigDict
import re

from .user import UserRole, UserStatus


# ═══════════════════════════════════════════════════════════════════════════════
# USER REGISTRATION
# ═══════════════════════════════════════════════════════════════════════════════

class RegisterUserRequest(BaseModel):
    """Request to register a new user account."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Rahul Sharma",
                "email": "rahul@example.com",
                "phone": "+919876543210",
                "password": "SecurePass123!"
            }
        }
    )
    
    name: str = Field(
        ...,
        min_length=2,
        max_length=100,
        description="User's full name"
    )
    email: str = Field(
        ...,
        description="Email address (must be unique)"
    )
    phone: str = Field(
        ...,
        description="Phone number with country code"
    )
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Password (min 8 characters)"
    )

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        """Validate email format."""
        email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        if not re.match(email_pattern, v):
            raise ValueError("Invalid email format")
        return v.lower()

    @field_validator("phone")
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

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        """Validate password strength."""
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        if not re.search(r"[A-Z]", v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not re.search(r"[a-z]", v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not re.search(r"\d", v):
            raise ValueError("Password must contain at least one digit")
        return v


class UserResponse(BaseModel):
    """User profile response (excludes sensitive data)."""
    
    user_id: str
    email: str
    name: str
    phone: str
    role: UserRole
    business_id: Optional[str]
    avatar_url: Optional[str]
    is_verified: bool
    status: UserStatus
    created_at: datetime
    last_login: Optional[datetime]


class AuthResponse(BaseModel):
    """Response after successful authentication."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "success": True,
                "message": "Login successful",
                "data": {
                    "user": {
                        "user_id": "user_abc123",
                        "email": "rahul@example.com",
                        "name": "Rahul Sharma",
                        "role": "business_owner"
                    },
                    "access_token": "eyJhbGciOiJIUzI1NiIs...",
                    "refresh_token": "eyJhbGciOiJIUzI1NiIs...",
                    "token_type": "Bearer",
                    "expires_in": 86400
                }
            }
        }
    )
    
    success: bool
    message: str
    data: Optional[Dict[str, Any]] = None


# ═══════════════════════════════════════════════════════════════════════════════
# LOGIN
# ═══════════════════════════════════════════════════════════════════════════════

class LoginRequest(BaseModel):
    """Request to login."""
    
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "email": "rahul@example.com",
                "password": "SecurePass123!"
            }
        }
    )
    
    email: str = Field(..., description="Email address")
    password: str = Field(..., description="Password")

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.lower().strip()


# ═══════════════════════════════════════════════════════════════════════════════
# TOKEN REFRESH
# ═══════════════════════════════════════════════════════════════════════════════

class RefreshTokenRequest(BaseModel):
    """Request to refresh access token."""
    
    refresh_token: str = Field(..., description="Refresh token")


class RefreshTokenResponse(BaseModel):
    """Response with new access token."""
    
    success: bool
    data: Optional[Dict[str, Any]] = None


# ═══════════════════════════════════════════════════════════════════════════════
# OTP VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

class VerifyUserOTPRequest(BaseModel):
    """Request to verify OTP for user account (email or phone)."""
    
    otp: str = Field(..., min_length=4, max_length=8, description="OTP code")
    phone: Optional[str] = Field(None, description="Phone number (for phone verification)")
    email: Optional[str] = Field(None, description="Email address (for email verification)")
    
    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: Optional[str]) -> Optional[str]:
        if v:
            return v.lower().strip()
        return v


class ResendOTPRequest(BaseModel):
    """Request to resend OTP."""
    
    phone: Optional[str] = Field(None, description="Phone number")
    email: Optional[str] = Field(None, description="Email address")
    channel: str = Field(
        default="email",
        description="OTP channel: 'email' or 'phone'"
    )
    purpose: str = Field(
        default="phone_verification",
        description="OTP purpose: phone_verification, email_verification, password_reset"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# PASSWORD MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

class ChangePasswordRequest(BaseModel):
    """Request to change password."""
    
    current_password: str = Field(..., description="Current password")
    new_password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="New password"
    )

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        """Validate password strength."""
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        if not re.search(r"[A-Z]", v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not re.search(r"[a-z]", v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not re.search(r"\d", v):
            raise ValueError("Password must contain at least one digit")
        return v


class ForgotPasswordRequest(BaseModel):
    """Request to initiate password reset."""
    
    email: str = Field(..., description="Email address")


class ResetPasswordRequest(BaseModel):
    """Request to reset password with OTP."""
    
    email: str = Field(..., description="Email address")
    otp: str = Field(..., description="OTP received")
    new_password: str = Field(..., min_length=8, description="New password")


# ═══════════════════════════════════════════════════════════════════════════════
# PROFILE UPDATE
# ═══════════════════════════════════════════════════════════════════════════════

class UpdateProfileRequest(BaseModel):
    """Request to update user profile."""
    
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    phone: Optional[str] = Field(None)
    avatar_url: Optional[str] = Field(None)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        cleaned = re.sub(r"[\s\-\(\)]", "", v)
        if not cleaned.startswith("+"):
            if cleaned.startswith("91") and len(cleaned) == 12:
                cleaned = "+" + cleaned
            elif len(cleaned) == 10:
                cleaned = "+91" + cleaned
        return cleaned


# ═══════════════════════════════════════════════════════════════════════════════
# COMMON RESPONSES
# ═══════════════════════════════════════════════════════════════════════════════

class SuccessResponse(BaseModel):
    """Generic success response."""
    
    success: bool = True
    message: str


class ErrorDetail(BaseModel):
    """Validation error detail."""
    
    field: str
    message: str


class AuthErrorResponse(BaseModel):
    """Authentication error response."""
    
    success: bool = False
    error: Dict[str, Any]
