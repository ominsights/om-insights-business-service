"""Auth route translation for service-layer domain errors."""

from fastapi import HTTPException

from services.common.exceptions import ServiceDomainError


def raise_auth_http_error(exc: ServiceDomainError) -> None:
    """Preserve the existing auth error envelope while services raise errors."""
    raise HTTPException(status_code=exc.status_code, detail=exc.to_error())

