"""
Auth session and token routes.

This module owns login, logout, and refresh-token transport. Account lifecycle
operations stay in `account_routes.py` so token-session work does not grow into
profile or deletion concerns.
"""

from fastapi import APIRouter, Depends, HTTPException
from shared_layer.exceptions import api_handler

from api.v1.auth.dependencies import get_auth_service
from models.identity.auth import AuthResponse, LoginRequest, RefreshTokenRequest, SuccessResponse
from services.auth_service import AuthService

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
    result = await service.login(request)

    if not result["success"]:
        error = result["error"]
        if error["code"] == "INVALID_CREDENTIALS":
            raise HTTPException(status_code=401, detail=error)
        if error["code"] in {"ACCOUNT_SUSPENDED", "ACCOUNT_NOT_VERIFIED"}:
            raise HTTPException(status_code=403, detail=error)
        raise HTTPException(status_code=400, detail=error)

    return result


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
    result = await service.refresh_token(request.refresh_token)

    if not result["success"]:
        raise HTTPException(status_code=401, detail=result["error"])

    return result
