"""
Auth API Routes.

Handles:
- User registration
- Login/logout
- Token refresh
- OTP verification
- Password management
- Profile management
"""

import sys
sys.path.insert(0, '..')

from fastapi import APIRouter, Depends, HTTPException, status, Header
from typing import Optional

from models.auth import (
    RegisterUserRequest,
    LoginRequest,
    RefreshTokenRequest,
    VerifyUserOTPRequest,
    ResendOTPRequest,
    ChangePasswordRequest,
    UpdateProfileRequest,
    AuthResponse,
    SuccessResponse,
)
from services.auth_service import AuthService
from api.v1.auth.dependencies import get_auth_service, get_current_user
from shared_layer.logging import StructuredLogger
from shared_layer.exceptions import api_handler

logger = StructuredLogger.get_logger("business-service")

router = APIRouter(prefix="/auth", tags=["auth"])


# ═══════════════════════════════════════════════════════════════════════════════
# REGISTRATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register new user",
    description="Create a new user account. OTP will be sent to phone for verification.",
)
@api_handler()
async def register(
    request: RegisterUserRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Register a new user account."""
    result = await service.register(request)
    
    if not result["success"]:
        error = result["error"]
        if error["code"] == "EMAIL_EXISTS":
            raise HTTPException(status_code=409, detail=error)
        elif error["code"] == "PHONE_EXISTS":
            raise HTTPException(status_code=409, detail=error)
        raise HTTPException(status_code=400, detail=error)
    
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# LOGIN / LOGOUT
# ═══════════════════════════════════════════════════════════════════════════════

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
    """Authenticate user and return tokens."""
    result = await service.login(request)
    
    if not result["success"]:
        error = result["error"]
        if error["code"] == "INVALID_CREDENTIALS":
            raise HTTPException(status_code=401, detail=error)
        elif error["code"] == "ACCOUNT_SUSPENDED":
            raise HTTPException(status_code=403, detail=error)
        elif error["code"] == "ACCOUNT_NOT_VERIFIED":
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
    """Logout and invalidate refresh token."""
    return await service.logout(request.refresh_token)


# ═══════════════════════════════════════════════════════════════════════════════
# TOKEN REFRESH
# ═══════════════════════════════════════════════════════════════════════════════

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
    """Refresh access token."""
    result = await service.refresh_token(request.refresh_token)
    
    if not result["success"]:
        raise HTTPException(status_code=401, detail=result["error"])
    
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# OTP VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/verify-otp",
    summary="Verify OTP",
    description="Verify account with OTP sent to email or phone.",
)
@api_handler()
async def verify_otp(
    request: VerifyUserOTPRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Verify OTP (email or phone)."""
    result = await service.verify_otp(
        phone=request.phone or "",
        otp=request.otp,
        email=request.email,
    )
    
    if not result["success"]:
        error = result["error"]
        if error["code"] == "TOO_MANY_ATTEMPTS":
            raise HTTPException(status_code=429, detail=error)
        raise HTTPException(status_code=400, detail=error)
    
    return result


@router.post(
    "/resend-otp",
    summary="Resend OTP",
    description="Request a new OTP via email or phone (rate limited to 3 per hour).",
)
@api_handler()
async def resend_otp(
    request: ResendOTPRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Resend OTP to email or phone."""
    result = await service.resend_otp(
        phone=request.phone or "",
        purpose=request.purpose,
        email=request.email,
        channel=request.channel,
    )
    
    if not result["success"]:
        error = result["error"]
        if error["code"] == "RATE_LIMITED":
            raise HTTPException(status_code=429, detail=error)
        raise HTTPException(status_code=400, detail=error)
    
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# CURRENT USER
# ═══════════════════════════════════════════════════════════════════════════════

@router.get(
    "/me",
    summary="Get current user",
    description="Get current user profile and associated business.",
)
@api_handler()
async def get_me(
    current_user: dict = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Get current user profile."""
    result = service.get_current_user(current_user["sub"])
    
    if not result:
        raise HTTPException(status_code=404, detail={
            "code": "USER_NOT_FOUND",
            "message": "User not found"
        })
    
    return {"success": True, "data": result}


@router.put(
    "/profile",
    summary="Update profile",
    description="Update current user's profile information.",
)
@api_handler()
async def update_profile(
    request: UpdateProfileRequest,
    current_user: dict = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Update user profile."""
    result = await service.update_profile(current_user["sub"], request)
    
    if not result["success"]:
        error = result["error"]
        if error["code"] == "PHONE_EXISTS":
            raise HTTPException(status_code=409, detail=error)
        raise HTTPException(status_code=400, detail=error)
    
    return result


# ═══════════════════════════════════════════════════════════════════════════════
# PASSWORD MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════

@router.post(
    "/change-password",
    response_model=SuccessResponse,
    summary="Change password",
    description="Change password (requires current password).",
)
@api_handler()
async def change_password(
    request: ChangePasswordRequest,
    current_user: dict = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Change user password."""
    result = await service.change_password(current_user["sub"], request)
    
    if not result["success"]:
        error = result["error"]
        if error["code"] == "INVALID_PASSWORD":
            raise HTTPException(status_code=400, detail=error)
        raise HTTPException(status_code=400, detail=error)
    
    return result
