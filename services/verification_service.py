"""
Verification Service.

Handles OTP generation, sending, and verification.
Uses shared_layer for logging.
"""

import sys
sys.path.insert(0, '..')

import hashlib
import secrets
from datetime import datetime
from typing import Tuple

from models.verification import OTPVerification, VerificationStatus
from models.business import BusinessStatus
from models.requests import VerifyOTPRequest, VerifyOTPResponse
from repositories.verification_repository import VerificationRepository
from repositories.business_repository import BusinessRepository
from repositories.phone_mapping_repository import PhoneMappingRepository
from adapters.gupshup_adapter import GupshupAdapter
from config.settings import Settings
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class VerificationService:
    """
    Service for OTP verification.
    
    Handles:
    1. OTP generation and sending via WhatsApp
    2. OTP verification
    3. Business status update after verification
    4. Phone mapping creation in MongoDB
    """
    
    def __init__(
        self,
        verification_repo: VerificationRepository,
        business_repo: BusinessRepository,
        phone_mapping_repo: PhoneMappingRepository,
        gupshup: GupshupAdapter,
        settings: Settings,
    ):
        """Initialize with dependencies."""
        self._verification_repo = verification_repo
        self._business_repo = business_repo
        self._phone_mapping_repo = phone_mapping_repo
        self._gupshup = gupshup
        self._settings = settings

    async def send_otp(
        self,
        business_id: str,
        phone_number: str,
        business_name: str,
    ) -> bool:
        """
        Generate and send OTP to a phone number.
        
        Args:
            business_id: Business being verified
            phone_number: Phone number to send OTP to
            business_name: Business name for message context
            
        Returns:
            True if OTP was sent successfully
        """
        # Generate OTP
        otp = self._generate_otp()
        otp_hash = self._hash_otp(otp)
        
        # Create verification record
        verification = OTPVerification.create(
            business_id=business_id,
            phone_number=phone_number,
            otp_hash=otp_hash,
            expiry_minutes=self._settings.otp_expiry_minutes,
            max_attempts=self._settings.otp_max_attempts,
        )
        
        self._verification_repo.create(verification)
        
        # Send OTP via WhatsApp
        sent = await self._gupshup.send_otp(
            phone_number=phone_number,
            otp=otp,
            business_name=business_name,
        )
        
        if sent:
            logger.info(f"OTP sent to {phone_number} for business {business_id}")
        else:
            logger.error(f"Failed to send OTP to {phone_number}")
        
        return sent

    async def verify_otp(
        self,
        request: VerifyOTPRequest,
    ) -> VerifyOTPResponse:
        """
        Verify an OTP.
        
        Args:
            request: Verification request with business_id and OTP
            
        Returns:
            Verification response with success status
        """
        # Get verification record
        verification = self._verification_repo.get_by_business_id(request.business_id)
        
        if not verification:
            return VerifyOTPResponse(
                success=False,
                business_id=request.business_id,
                status=BusinessStatus.DRAFT,
                message="No pending verification found. Please request a new OTP.",
            )
        
        # Check if expired
        if verification.is_expired:
            self._verification_repo.delete(request.business_id)
            return VerifyOTPResponse(
                success=False,
                business_id=request.business_id,
                status=BusinessStatus.DRAFT,
                message="OTP has expired. Please request a new OTP.",
            )
        
        # Check if max attempts exceeded
        if not verification.can_attempt:
            return VerifyOTPResponse(
                success=False,
                business_id=request.business_id,
                status=BusinessStatus.DRAFT,
                message="Maximum verification attempts exceeded. Please request a new OTP.",
                attempts_remaining=0,
            )
        
        # Verify OTP
        otp_hash = self._hash_otp(request.otp)
        
        if otp_hash != verification.otp_hash:
            # Increment attempts
            verification = self._verification_repo.increment_attempts(request.business_id)
            attempts_remaining = verification.max_attempts - verification.attempts
            
            return VerifyOTPResponse(
                success=False,
                business_id=request.business_id,
                status=BusinessStatus.DRAFT,
                message=f"Invalid OTP. {attempts_remaining} attempts remaining.",
                attempts_remaining=attempts_remaining,
            )
        
        # OTP is valid - mark as verified
        self._verification_repo.mark_verified(request.business_id)
        
        # Update business status
        business = self._business_repo.get_by_id(request.business_id)
        if business:
            # Mark WhatsApp as verified
            self._business_repo.mark_whatsapp_verified(request.business_id)
            
            # Update status to PENDING (awaiting data review)
            self._business_repo.update_status(
                request.business_id,
                BusinessStatus.PENDING,
            )
            
            # Create phone mapping in MongoDB
            self._phone_mapping_repo.create_mapping(
                phone_number=business.contact.whatsapp,
                business_id=business.business_id,
                business_name=business.business_name,
            )
            
            # Send welcome message
            await self._gupshup.send_welcome_message(
                phone_number=business.contact.whatsapp,
                business_name=business.business_name,
            )
            
            logger.info(f"Business {request.business_id} verified successfully")
            
            return VerifyOTPResponse(
                success=True,
                business_id=request.business_id,
                status=BusinessStatus.PENDING,
                message="WhatsApp number verified successfully! Please complete your business profile.",
                next_step="complete_profile",
            )
        
        return VerifyOTPResponse(
            success=False,
            business_id=request.business_id,
            status=BusinessStatus.DRAFT,
            message="Business not found. Please register again.",
        )

    async def resend_otp(self, business_id: str) -> Tuple[bool, str]:
        """
        Resend OTP for a business.
        
        Returns:
            Tuple of (success, message)
        """
        business = self._business_repo.get_by_id(business_id)
        
        if not business:
            return False, "Business not found"
        
        if business.whatsapp_verified:
            return False, "WhatsApp already verified"
        
        sent = await self.send_otp(
            business_id=business_id,
            phone_number=business.contact.whatsapp,
            business_name=business.business_name,
        )
        
        if sent:
            return True, f"OTP sent to {business.contact.whatsapp}"
        else:
            return False, "Failed to send OTP. Please try again."

    def _generate_otp(self) -> str:
        """Generate a random OTP."""
        length = self._settings.otp_length
        return "".join(secrets.choice("0123456789") for _ in range(length))

    def _hash_otp(self, otp: str) -> str:
        """Hash an OTP for secure storage."""
        return hashlib.sha256(otp.encode()).hexdigest()
