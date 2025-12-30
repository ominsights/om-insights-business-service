"""
Business Service Exceptions.

Custom exceptions for the business service that integrate with
shared_layer centralized exception handling.
"""

import sys
sys.path.insert(0, '..')

from shared_layer.exceptions import OmInsightsException, ErrorCodeRegistry


class BusinessServiceException(OmInsightsException):
    """Base exception for all business service errors."""
    pass


class BusinessNotFoundException(BusinessServiceException):
    """Raised when a business is not found."""
    
    def __init__(self, business_id: str):
        super().__init__(
            message=f"Business not found: {business_id}",
            stage="business_lookup",
            component="BusinessRepository",
            details={"business_id": business_id},
        )


class BusinessAlreadyExistsException(BusinessServiceException):
    """Raised when trying to register a business that already exists."""
    
    def __init__(self, whatsapp_number: str, existing_business_name: str):
        super().__init__(
            message=f"WhatsApp number {whatsapp_number} is already registered to business: {existing_business_name}",
            stage="registration",
            component="RegistrationService",
            details={
                "whatsapp_number": whatsapp_number,
                "existing_business": existing_business_name,
            },
        )


class InvalidStatusTransitionException(BusinessServiceException):
    """Raised when an invalid status transition is attempted."""
    
    def __init__(self, business_id: str, current_status: str, requested_status: str):
        super().__init__(
            message=f"Invalid status transition: {current_status} → {requested_status}",
            stage="status_change",
            component="StatusService",
            details={
                "business_id": business_id,
                "current_status": current_status,
                "requested_status": requested_status,
            },
        )


class OTPVerificationException(BusinessServiceException):
    """Raised when OTP verification fails."""
    
    def __init__(self, business_id: str, reason: str, attempts_remaining: int = None):
        details = {"business_id": business_id, "reason": reason}
        if attempts_remaining is not None:
            details["attempts_remaining"] = attempts_remaining
            
        super().__init__(
            message=f"OTP verification failed: {reason}",
            stage="otp_verification",
            component="VerificationService",
            details=details,
        )


class OTPExpiredException(OTPVerificationException):
    """Raised when OTP has expired."""
    
    def __init__(self, business_id: str):
        super().__init__(
            business_id=business_id,
            reason="OTP has expired. Please request a new OTP.",
        )


class OTPMaxAttemptsException(OTPVerificationException):
    """Raised when max OTP attempts exceeded."""
    
    def __init__(self, business_id: str):
        super().__init__(
            business_id=business_id,
            reason="Maximum verification attempts exceeded. Please request a new OTP.",
            attempts_remaining=0,
        )


class WhatsAppAlreadyVerifiedException(BusinessServiceException):
    """Raised when trying to verify an already verified WhatsApp number."""
    
    def __init__(self, business_id: str):
        super().__init__(
            message="WhatsApp number is already verified",
            stage="otp_verification",
            component="VerificationService",
            details={"business_id": business_id},
        )


class GupshupException(BusinessServiceException):
    """Raised when Gupshup API call fails."""
    
    def __init__(self, operation: str, error_message: str):
        super().__init__(
            message=f"WhatsApp API error: {error_message}",
            stage="whatsapp_messaging",
            component="GupshupAdapter",
            details={"operation": operation},
        )


# Register all business service exceptions with appropriate HTTP status codes
def register_business_exceptions():
    """Register business service exceptions with the error code registry."""
    ErrorCodeRegistry.register_batch({
        # 404 Not Found
        BusinessNotFoundException: ("BS-NFD-001", 404),
        
        # 409 Conflict
        BusinessAlreadyExistsException: ("BS-CNF-001", 409),
        
        # 400 Bad Request
        InvalidStatusTransitionException: ("BS-VAL-001", 400),
        OTPVerificationException: ("BS-OTP-001", 400),
        OTPExpiredException: ("BS-OTP-002", 400),
        OTPMaxAttemptsException: ("BS-OTP-003", 400),
        WhatsAppAlreadyVerifiedException: ("BS-OTP-004", 400),
        
        # 502 Bad Gateway (external service)
        GupshupException: ("BS-EXT-001", 502),
        
        # Generic business service error
        BusinessServiceException: ("BS-GEN-001", 400),
    })


# Auto-register on import
register_business_exceptions()
