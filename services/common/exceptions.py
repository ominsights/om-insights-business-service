"""Safe service-layer exceptions.

Services raise these for expected business failures. Routes and handlers can
translate them to HTTP responses without inspecting ad hoc ``{"success": false}``
dicts or leaking repository/provider details to the browser.
"""

from __future__ import annotations


class ServiceDomainError(Exception):
    """Base class for expected, user-safe service failures."""

    status_code = 400

    def __init__(self, code: str, message: str, *, status_code: int | None = None):
        self.code = code
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        super().__init__(code)

    def to_error(self) -> dict[str, str]:
        """Return the existing Business Service error envelope detail shape."""
        return {"code": self.code, "message": self.message}


class ConflictServiceError(ServiceDomainError):
    """Expected conflict such as duplicate email, phone, or business identity."""

    status_code = 409


class UnauthorizedServiceError(ServiceDomainError):
    """Authentication failed or token is invalid."""

    status_code = 401


class ForbiddenServiceError(ServiceDomainError):
    """Authenticated caller is not allowed to perform the action."""

    status_code = 403


class NotFoundServiceError(ServiceDomainError):
    """Requested business-owned resource was not found in the caller scope."""

    status_code = 404


class RateLimitedServiceError(ServiceDomainError):
    """Caller hit a configured rate limit."""

    status_code = 429


def service_error_result(exc: ServiceDomainError) -> dict:
    """Compatibility result for legacy route code that still checks success."""
    return {"success": False, "error": exc.to_error()}

