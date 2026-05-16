"""
Auth dependency providers.

Thin wrappers over the unified Container for auth-specific dependencies.
"""

from typing import Optional

from fastapi import Depends, Header, HTTPException, Request, status
from shared_layer.logging import StructuredLogger

from container import get_container

logger = StructuredLogger.get_logger("business-service")


def _fresh_current_user(claims: dict) -> dict | None:
    """Hydrate token claims from current BS identity/workspace state."""
    return get_auth_service().refresh_principal_claims(claims)


def get_auth_container():
    """Get the unified container (kept for backward compat in routes)."""
    return get_container()


def get_auth_service():
    """Get auth service instance."""
    return get_container().auth_service


async def get_current_user(
    authorization: Optional[str] = Header(None, alias="Authorization"),
    request: "Request" = None,
) -> dict:
    """
    Extract user identity from the request.

    Resolution order (first match wins):
      1. API Gateway HTTP API JWT Authorizer claims
         (available in request.scope["aws.event"]["requestContext"]["authorizer"]["jwt"]["claims"])
      2. ALB / Mangum ASGI scope authorizer
      3. Standard Bearer token from Authorization header (local dev)

    In production, API Gateway validates the JWT before it reaches Lambda,
    so claims are pre-validated. In local dev, we fall back to reading
    the Authorization header and decoding with our own JWTProvider.
    """
    # ── Path 1: API Gateway JWT Authorizer (prod) ──────────────────────
    if request is not None:
        aws_event = (
            request.scope.get("aws.event", {}) if hasattr(request, "scope") else {}
        )
        authorizer = aws_event.get("requestContext", {}).get("authorizer", {})
        # HTTP API JWT authorizer puts claims under "jwt.claims"
        jwt_claims = authorizer.get("jwt", {}).get("claims", {})
        if jwt_claims and jwt_claims.get("sub"):
            fresh_claims = _fresh_current_user(jwt_claims)
            if fresh_claims:
                return fresh_claims
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_TOKEN", "message": "Invalid or expired token"},
                headers={"WWW-Authenticate": "Bearer"},
            )
        # Lambda authorizer or ALB puts claims directly
        if authorizer.get("sub"):
            fresh_claims = _fresh_current_user(authorizer)
            if fresh_claims:
                return fresh_claims
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_TOKEN", "message": "Invalid or expired token"},
                headers={"WWW-Authenticate": "Bearer"},
            )

    # ── Path 2: Bearer token from Authorization header (local dev) ────
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "MISSING_TOKEN",
                "message": "Authorization header is required",
            },
            headers={"WWW-Authenticate": "Bearer"},
        )

    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "INVALID_TOKEN_FORMAT",
                "message": "Invalid authorization header format",
            },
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

    fresh_claims = _fresh_current_user(payload)
    if not fresh_claims:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Invalid or expired token"},
            headers={"WWW-Authenticate": "Bearer"},
        )

    return fresh_claims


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
