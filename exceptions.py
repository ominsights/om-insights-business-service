"""
Business Service Exceptions.

Custom exceptions that integrate with shared_layer centralized error handling.
"""

from shared_layer.exceptions import ErrorCodeRegistry, OmInsightsException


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


class CustomToolLimitExceededException(BusinessServiceException):
    """Raised when a business exceeds the maximum number of custom tools."""

    def __init__(self, business_id: str, max_tools: int):
        super().__init__(
            message=(
                f"Maximum of {max_tools} custom tools per business reached. "
                "Delete an existing tool to create a new one."
            ),
            stage="custom_tool_create",
            component="CustomToolService",
            details={"business_id": business_id, "max_tools": max_tools},
        )


class CustomToolNameConflictException(BusinessServiceException):
    """Raised when a custom tool name conflicts with an existing tool."""

    def __init__(self, business_id: str, tool_name: str):
        super().__init__(
            message="A tool with a similar name already exists. Please choose a different name.",
            stage="custom_tool_create",
            component="CustomToolService",
            details={"business_id": business_id, "tool_name": tool_name},
        )


class CustomToolAuthoringDisabledException(BusinessServiceException):
    """Raised when a request attempts to mutate custom tools while authoring is disabled."""

    def __init__(self, business_id: str, tool_name: str):
        super().__init__(
            message="Custom tool authoring is paused while the tool boundary is hardened.",
            stage="tool_config_update",
            component="ToolConfigService",
            details={"business_id": business_id, "tool_name": tool_name},
        )


class EntitlementDeniedException(BusinessServiceException):
    """Raised when a business plan or grant does not allow a requested action."""

    def __init__(self, denial_detail: dict):
        message = denial_detail.get("message") or "Your current plan does not include this action."
        super().__init__(
            message=message,
            stage="entitlement_check",
            component="EntitlementService",
            details=denial_detail,
        )


def register_business_exceptions():
    """Register business service exceptions with the error code registry."""
    ErrorCodeRegistry.register_batch(
        {
            BusinessNotFoundException: ("BS-NFD-001", 404),
            BusinessAlreadyExistsException: ("BS-CNF-001", 409),
            InvalidStatusTransitionException: ("BS-VAL-001", 400),
            CustomToolLimitExceededException: ("BS-CTL-001", 400),
            CustomToolNameConflictException: ("BS-CTL-002", 409),
            CustomToolAuthoringDisabledException: ("BS-CTL-003", 403),
            EntitlementDeniedException: ("BS-ENT-001", 403),
            BusinessServiceException: ("BS-GEN-001", 400),
        }
    )
