"""
OTP Verification models.

Handles WhatsApp OTP verification for business registration.
"""

from datetime import datetime, timedelta
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class VerificationStatus(str, Enum):
    """OTP verification status."""
    
    PENDING = "pending"       # OTP sent, awaiting verification
    VERIFIED = "verified"     # OTP verified successfully
    EXPIRED = "expired"       # OTP expired
    FAILED = "failed"         # Max attempts exceeded


class OTPVerification(BaseModel):
    """
    OTP verification record.
    
    Stored temporarily during the verification process.
    """
    
    business_id: str = Field(..., description="Business being verified")
    phone_number: str = Field(..., description="Phone number to verify")
    otp_hash: str = Field(..., description="Hashed OTP (never store plain)")
    
    status: VerificationStatus = Field(
        default=VerificationStatus.PENDING,
        description="Current verification status"
    )
    
    attempts: int = Field(default=0, description="Number of verification attempts")
    max_attempts: int = Field(default=3, description="Maximum allowed attempts")
    
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        description="When OTP was generated"
    )
    expires_at: datetime = Field(
        ...,
        description="When OTP expires"
    )
    verified_at: Optional[datetime] = Field(
        None,
        description="When verification succeeded"
    )

    @classmethod
    def create(
        cls,
        business_id: str,
        phone_number: str,
        otp_hash: str,
        expiry_minutes: int = 10,
        max_attempts: int = 3,
    ) -> "OTPVerification":
        """Create a new OTP verification record."""
        now = datetime.utcnow()
        return cls(
            business_id=business_id,
            phone_number=phone_number,
            otp_hash=otp_hash,
            expires_at=now + timedelta(minutes=expiry_minutes),
            max_attempts=max_attempts,
        )

    @property
    def is_expired(self) -> bool:
        """Check if OTP has expired."""
        return datetime.utcnow() > self.expires_at

    @property
    def can_attempt(self) -> bool:
        """Check if more attempts are allowed."""
        return self.attempts < self.max_attempts and not self.is_expired

    def record_attempt(self) -> None:
        """Record a verification attempt."""
        self.attempts += 1
        if self.attempts >= self.max_attempts:
            self.status = VerificationStatus.FAILED

    def mark_verified(self) -> None:
        """Mark as successfully verified."""
        self.status = VerificationStatus.VERIFIED
        self.verified_at = datetime.utcnow()

    def mark_expired(self) -> None:
        """Mark as expired."""
        self.status = VerificationStatus.EXPIRED
