"""
Auth dependency providers.

Thin wrappers over the unified Container for auth-specific dependencies.
"""

from typing import Optional

from fastapi import Depends, HTTPException, status, Header

from container import get_container
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


def get_auth_container():
    """Get the unified container (kept for backward compat in routes)."""
    return get_container()


def get_auth_service():
    """Get auth service instance."""
    return get_container().auth_service


async def get_current_user(
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> dict:
    """
    Extract and validate Bearer token from Authorization header.
    Returns decoded JWT payload with user info.
    """
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "MISSING_TOKEN", "message": "Authorization header is required"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN_FORMAT", "message": "Invalid authorization header format"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = parts[1]
    auth_service = get_auth_service()
    payload = auth_service.validate_access_token(token)

    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Invalid or expired token"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


async def get_current_admin(
    current_user: dict = Depends(get_current_user),
) -> dict:
    """Ensure current user is an admin."""
    if current_user.get("role") not in ["admin", "super_admin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "NOT_ADMIN", "message": "Admin access required"},
        )
    return current_user
