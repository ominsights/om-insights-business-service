"""Shared-secret guard for service-to-service Business Service routes."""

import secrets
from typing import Any, Mapping, Optional

from shared_layer.logging import StructuredLogger

from config.settings import Settings, get_settings

logger = StructuredLogger.get_logger("business-service.internal-auth")

INTERNAL_SERVICE_KEY_HEADER = "X-Internal-Service-Key"
_STRICT_ENVIRONMENTS = {"prod", "production", "stage", "staging"}


class InternalServiceAuthError(Exception):
    """Raised when an internal service route is called without the shared key."""


def require_internal_service_request(headers: Mapping[str, Any], settings: Optional[Settings] = None) -> None:
    """Validate the shared internal service key, failing closed outside local/dev."""
    settings = settings or get_settings()
    expected = (getattr(settings, "internal_service_api_key", None) or "").strip()
    environment = (getattr(settings, "environment", "") or "").lower()

    if not expected:
        if environment in _STRICT_ENVIRONMENTS:
            logger.error("Internal service key is not configured; rejecting request", environment=environment)
            raise InternalServiceAuthError()
        logger.warning(
            "Internal service key is not configured; allowing internal route in non-production", environment=environment
        )
        return

    provided = _get_header(headers, INTERNAL_SERVICE_KEY_HEADER)
    if not provided or not secrets.compare_digest(provided.strip(), expected):
        raise InternalServiceAuthError()


def _get_header(headers: Mapping[str, Any], name: str) -> str:
    """Case-insensitive header lookup for API Gateway and FastAPI callers."""
    if not headers:
        return ""
    lower_name = name.lower()
    for key, value in headers.items():
        if str(key).lower() == lower_name:
            return str(value or "")
    return ""
