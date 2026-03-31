"""
Business Service Exceptions.

Custom exceptions that integrate with shared_layer centralized error handling.
"""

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

    def __init__(self, identifier: str, existing_business_name: str):
        super().__init__(
            message=f"Business already registered: {existing_business_name}",
            stage="registration",
            component="RegistrationService",
            details={
                "identifier": identifier,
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


def register_business_exceptions():
    """Register business service exceptions with the error code registry."""
    ErrorCodeRegistry.register_batch({
        BusinessNotFoundException: ("BS-NFD-001", 404),
        BusinessAlreadyExistsException: ("BS-CNF-001", 409),
        InvalidStatusTransitionException: ("BS-VAL-001", 400),
        BusinessServiceException: ("BS-GEN-001", 400),
    })
