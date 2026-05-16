"""
Auth session and token routes.

This module owns login, logout, and refresh-token transport. Account lifecycle
operations stay in `account_routes.py` so token-session work does not grow into
profile or deletion concerns.
"""

from fastapi import APIRouter, Depends
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_auth_service
from api.v1.auth.service_errors import raise_auth_http_error
from models.identity.auth import AuthResponse, LoginRequest, RefreshTokenRequest, SuccessResponse
from services.common.exceptions import ServiceDomainError
from services.identity.auth_service import AuthService

router = APIRouter()


@router.post(
    "/login",
    response_model=AuthResponse,
    summary="User login",
    description="Authenticate with email and password to get access tokens.",
)
@api_handler()
async def login(
    request: LoginRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Authenticate a user and return access/refresh tokens."""
    try:
        return await service.login(request)
    except ServiceDomainError as exc:
        raise_auth_http_error(exc)


@router.post(
    "/logout",
    response_model=SuccessResponse,
    summary="User logout",
    description="Invalidate refresh token and end session.",
)
@api_handler()
async def logout(
    request: RefreshTokenRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Invalidate the refresh token for a session."""
    return await service.logout(request.refresh_token)


@router.post(
    "/refresh",
    summary="Refresh access token",
    description="Get a new access token using refresh token.",
)
@api_handler()
async def refresh_token(
    request: RefreshTokenRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Issue a new access token from a valid refresh token."""
    try:
        return await service.refresh_token(request.refresh_token)
    except ServiceDomainError as exc:
        raise_auth_http_error(exc)
